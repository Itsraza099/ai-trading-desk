"""Real-time price watcher (paper only): limit fills, stops, first targets, trailing stops and time exits happen at
the moment price gets there, instead of at the next 15-minute run.

It listens to Hyperliquid's public trade stream (no keys), buckets trades by second, and applies them to the paper
accounts with the very same PaperExchange.on_candle logic the 15-minute replay uses. Alerts go out immediately.
Scans, AI calls, risk state and the kill switch stay on the 15-minute run.

Who processes which stretch of time (so nothing is counted twice):
- the watcher covers every second from `tick_until:<symbol>` onwards, contiguously: after a disconnect or restart it
  first backfills the gap from 1-minute candles;
- the 15-minute run skips any candle that starts before `tick_until`. If the watcher is down for more than a few
  minutes (or is behind), the run first catches up from 1-minute candles itself (catch_up below), then replays the rest as before.
Both hold data/desk.lock while they touch the accounts. Kept small for the 1 GB server: no pandas, no ccxt.
"""
from __future__ import annotations

import asyncio
import contextlib
import fcntl
import json
import logging
import time
from pathlib import Path

import requests

from .alerts import Alerter
from .journal import Journal
from .pricefmt import px
from .simulator import Order, PaperExchange, Position

log = logging.getLogger("crypto_desk.watcher")
WS = "wss://api.hyperliquid.xyz/ws"
INFO = "https://api.hyperliquid.xyz/info"


@contextlib.contextmanager
def desk_lock(root: Path, blocking: bool = True):
    """Exclusive lock on the paper accounts (the 15-minute run and the watcher)."""
    p = Path(root) / "data" / "desk.lock"
    p.parent.mkdir(parents=True, exist_ok=True)
    f = open(p, "a+")
    try:
        try:
            fcntl.flock(f, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
        except BlockingIOError:
            yield False
            return
        yield True
    finally:
        fcntl.flock(f, fcntl.LOCK_UN)
        f.close()


def candles_1m(coin: str, start: int, end: int, post=requests.post) -> list[list]:
    """Hyperliquid 1-minute candles [ts, o, h, l, c] for [start, end)."""
    out = []
    while start < end:
        r = post(INFO, json={"type": "candleSnapshot", "req": {"coin": coin, "interval": "1m", "startTime": start,
                                                                   "endTime": end - 1}}, timeout=20)
        rows = [[int(c["t"]), float(c["o"]), float(c["h"]), float(c["l"]), float(c["c"])] for c in r.json()]
        rows = [x for x in rows if start <= x[0] < end and x[0] + 60_000 <= end]
        if not rows:
            break
        out += rows
        start = rows[-1][0] + 60_000
    return out


class Watcher:
    def __init__(self, cfg, journal: Journal | None = None, alerter: Alerter | None = None):
        self.cfg = cfg
        p = cfg.raw["intraday"]
        self.p = p
        self.symbols = list(cfg.symbols) + [x for x in p.get("extra_symbols") or [] if x not in cfg.symbols]
        path = Path(p.get("db", "data/intraday.db"))
        self.journal = journal or Journal(path if path.is_absolute() else cfg.root / path)
        self.journal.db.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)")
        s = cfg.sim
        self.sim = PaperExchange(s["maker_fee"], s["taker_fee"], s["slippage_bps"], s["funding_hours_utc"])
        self.bal = float(p.get("starting_balance", 200))
        self.accts = {n: a for n, a in p["accounts"].items()}
        self.profiles = {n: cfg.risk_profile(a.get("risk_profile", "intraday_standard")).name for n, a in self.accts.items()}
        self.alert = alerter or Alerter(cfg.raw.get("alerts", {}), prefix="[crypto-desk PAPER intraday]")
        self.buckets: dict[str, dict[int, list]] = {s: {} for s in self.symbols}   # symbol -> second -> [o,h,l,c]
        self.levels: dict[str, list[tuple[str, float]]] = {}
        self.messages: list[str] = []
        self.last_px: dict[str, float] = {}
        self.risk_lv: dict[str, dict] = {}       # account -> cached balance, positions and the equity levels that matter
        self.pending: list[dict] = []
        w = cfg.raw.get("watcher") or {}
        self.liq_warn_pct = float(w.get("liq_warn_pct", 3.0))

    # --- kv -------------------------------------------------------------------------------
    def _kv(self, k, default=None):
        r = self.journal.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else default

    def _set(self, k, v):
        self.journal.db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (k, json.dumps(v, default=str)))

    def covered_from(self, sym: str, now_ms: int) -> int:
        """First millisecond not yet processed for this symbol (by the watcher or the 15-minute replay)."""
        last15 = self._kv(f"last15:{sym}")
        tu = self._kv(f"tick_until:{sym}")
        cands = [x for x in (tu, None if last15 is None else last15 + 900_000) if x]
        return max(cands) if cands else now_ms

    # --- trades in ---------------------------------------------------------------------------
    def on_trade(self, sym: str, price: float, ts: int) -> bool:
        """Add a trade; True when it crosses an order, stop or target (so it's worth processing now)."""
        b = self.buckets.setdefault(sym, {}).setdefault(ts // 1000 * 1000, [price, price, price, price])
        b[1], b[2], b[3] = max(b[1], price), min(b[2], price), price
        self.last_px[sym] = price
        for kind, lvl in self.levels.get(sym, []):
            if (kind == "up" and price >= lvl) or (kind == "dn" and price <= lvl):
                return True
        for r in self.risk_lv.values():           # live equity vs the daily stop, weekly pause and kill switch
            if r["syms"] and sym in r["syms"] and r["trip"]:
                eq = r["balance"] + sum(max((self.last_px.get(ps, e) - e) * q * g, -m) for ps, e, q, g, m in r["pos"])
                if eq <= r["trip"]:
                    return True
        return False

    def refresh_levels(self):
        """Prices that matter right now (read-only): resting limits, stops, first targets, targets, liquidation."""
        lv: dict[str, list] = {}
        for name in self.accts:
            for o in self._kv(f"orders:{name}", []):
                lv.setdefault(o["symbol"], []).append(("dn" if o["side"] == "long" else "up", o["price"]))
            for t in self.journal.db.execute("SELECT symbol, position FROM trades WHERE account=? AND status='open'", (name,)):
                d = json.loads(t["position"] or "{}")
                long_ = d.get("side") == "long"
                for k in ("stop", "liq"):
                    if d.get(k):
                        lv.setdefault(t["symbol"], []).append(("dn" if long_ else "up", d[k]))
                for k in ("tp1", "target"):
                    if d.get(k):
                        lv.setdefault(t["symbol"], []).append(("up" if long_ else "dn", d[k]))
                if d.get("liq") and not self._kv(f"liqwarn:{d.get('trade_id') or t['symbol']}:{name}"):
                    f = 1 + self.liq_warn_pct / 100 * (1 if long_ else -1)
                    lv.setdefault(t["symbol"], []).append(("dn" if long_ else "up", d["liq"] * f))
        self.levels = lv
        self.refresh_risk()

    def refresh_risk(self):
        """Equity levels at which a trade should be applied at once: the kill switch, and the daily loss stop and
        weekly pause unless already flagged. The limit values come from the risk profiles and are never changed."""
        out = {}
        for name, a in self._load().items():
            prof = self.cfg.risk_profile(self.accts[name].get("risk_profile", "intraday_standard"))
            lv = []
            if not a.halted and a.peak_equity:
                lv.append(a.peak_equity * (1 - prof.kill_switch_drawdown))
            if a.day_start_equity and not self._kv(f"riskflag:{name}:daily:{a.day_key}"):
                lv.append(a.day_start_equity * (1 - prof.daily_loss_stop))
            if a.week_start_equity and not self._kv(f"riskflag:{name}:weekly:{a.week_key}"):
                lv.append(a.week_start_equity * (1 - prof.weekly_loss_pause))
            out[name] = {"balance": a.balance, "syms": {p.symbol for p in a.positions}, "trip": max(lv) if lv else None,
                         "pos": [(p.symbol, p.entry, p.qty, p.sign, p.margin) for p in a.positions]}
        self.risk_lv = out

    # --- apply to the paper accounts -----------------------------------------------------------
    def _load(self):
        accts = {}
        for name in self.accts:
            a = self.journal.load_account(name, self.bal)
            a.orders = [Order(**o) for o in self._kv(f"orders:{name}", [])]
            accts[name] = a
        return accts

    def _say(self, account: str, subject: str, body: str):
        self.journal.log_event(account, subject.split(" ")[0].lower(), body)
        tag = f"{account} EXPERIMENTAL" if self.accts.get(account, {}).get("experimental") else account
        self.alert.send(f"[{tag}] {subject}", body + "\n(real-time watcher)")
        self.messages.append(f"[{account}] {subject}")

    def apply(self, bars: dict[str, list[list]], accts: dict | None = None) -> list[str]:
        """Apply bars [ts, o, h, l, c, bar_ms] per symbol, journal fills and alert. Caller holds the lock."""
        accts = accts or self._load()
        for sym, rows in bars.items():
            for ts, o, h, l, c, bar_ms in rows:
                for name, a in accts.items():
                    tp1_before = {p.trade_id: p.tp1 for p in a.positions if p.symbol == sym}
                    fills = self.sim.on_candle(a, sym, o, h, l, c, ts, bar_ms)
                    for od, pos in self.sim.filled:
                        self.journal.open_trade(pos, od.playbook, od.meta.get("decision_id"))
                        self._say(od.account, f"FILLED {pos.side.upper()} {pos.symbol.split('/')[0]}",
                                  f"{pos.qty:g} @ {px(pos.entry)} ({pos.leverage:g}x margin). Stop {px(pos.stop)}, "
                                  f"first target {px(pos.tp1)}, liquidation {px(pos.liq)}.")
                    for od, why in self.sim.cancelled:
                        self.journal.log_event(od.account, "order_cancelled", f"{od.symbol} {od.side} @ {od.price}: {why}")
                    self.sim.filled.clear()
                    self.sim.cancelled.clear()
                    for p in a.positions:
                        if p.symbol == sym and tp1_before.get(p.trade_id) is not None and p.tp1 is None:
                            self._say(name, f"FIRST TARGET {p.side.upper()} {sym.split('/')[0]}",
                                      f"Took {p.tp1_frac:.0%} off; {p.partial_pnl:+.2f} USD banked. Stop moved to "
                                      f"break-even {px(p.stop)}; the rest trails.")
                    self._closed(fills)
            if rows:
                self._set(f"tick_until:{sym}", rows[-1][0] + rows[-1][5])
                self.last_px.setdefault(sym, rows[-1][4])
        self._save(accts)
        return self.messages

    def _closed(self, fills):
        for f in fills:
            p = f.position
            if p.trade_id:
                self.journal.close_trade(f)
            self._say(p.account, f"CLOSED {p.side.upper()} {p.symbol.split('/')[0]} ({f.reason})",
                      f"Exit ~{px(f.exit_price)}, entry {px(p.entry)}. Net {f.net_pnl:+.2f} USD "
                      f"(incl. {p.partial_pnl:+.2f} taken at the first target).")
            self.pending.append({"position": p.to_dict(), "exit_price": f.exit_price, "reason": f.reason,
                                 "ts": f.ts, "exit_fee": f.exit_fee, "gross_pnl": f.gross_pnl})

    def _save(self, accts: dict):
        for name, a in accts.items():
            self.journal.save_account(a, self.profiles[name])
            self._set(f"orders:{name}", [o.__dict__ for o in a.orders])
        if self.pending:                               # the 15-minute run writes the AI post-trade reviews
            self._set("watcher_reviews", (self._kv("watcher_reviews", []) + self.pending)[-50:])
            self.pending = []
        self.journal.db.commit()

    def check_risk(self, accts: dict, now_ms: int) -> list[str]:
        """Live risk: the kill switch flattens and halts at once; the daily loss stop and weekly pause cancel resting
        entries at once (new trades were already blocked by them); a position within liq_warn_pct of liquidation is
        warned about once. Uses the account's own risk profile; never changes a limit. Caller holds the lock."""
        from datetime import datetime, timezone

        from .risk import RiskManager
        now = datetime.fromtimestamp(now_ms / 1000, timezone.utc)
        changed = False
        for name, a in accts.items():
            prof = self.cfg.risk_profile(self.accts[name].get("risk_profile", "intraday_standard"))
            eq = a.equity(self.last_px)
            before = (a.day_key, a.week_key, round(a.peak_equity, 6), a.halted)
            ev = RiskManager(prof).update_state(a, eq, now)
            changed |= before != (a.day_key, a.week_key, round(a.peak_equity, 6), a.halted)
            if "kill_switch" in ev:
                self.sim.cancel_orders(a, None, "kill_switch")
                for p in list(a.positions):
                    price = self.last_px.get(p.symbol, p.entry)
                    self._closed(self.sim.flatten(a, p.symbol, price, price, now_ms, "kill_switch"))
                self._say(name, "KILL SWITCH", a.halt_reason + f". Halted until: uv run crypto-desk intraday reset-halt "
                          f"--account {name}")
                changed = True
                continue
            for kind, start, lim, key, until in (("daily", a.day_start_equity, prof.daily_loss_stop, a.day_key, "tomorrow (UTC)"),
                                                 ("weekly", a.week_start_equity, prof.weekly_loss_pause, a.week_key, "next week")):
                dd = 1 - eq / start if start else 0
                flag = f"riskflag:{name}:{kind}:{key}"
                if dd >= lim and not self._kv(flag):
                    self._set(flag, now_ms)
                    n = len(a.orders)
                    self.sim.cancel_orders(a, None, f"{kind}_loss")
                    self._say(name, f"{kind.upper()} LOSS {'STOP' if kind == 'daily' else 'PAUSE'}",
                              f"Down {dd:.1%} ({'today' if kind == 'daily' else 'this week'}; limit {lim:.0%}). No new trades "
                              f"until {until}; {n} resting order(s) cancelled. Open positions keep their stops.")
                    changed = True
            for p in a.positions:
                price = self.last_px.get(p.symbol)
                key = f"liqwarn:{p.trade_id or p.symbol}:{name}"
                if price and abs(price - p.liq) / price * 100 < self.liq_warn_pct and not self._kv(key):
                    self._set(key, now_ms)
                    self._say(name, f"NEAR LIQUIDATION {p.side.upper()} {p.symbol.split('/')[0]}",
                              f"Price {px(price)} is {abs(price - p.liq) / price:.1%} from liquidation {px(p.liq)}; "
                              f"stop {px(p.stop)}.")
        for od, why in self.sim.cancelled:
            self.journal.log_event(od.account, "order_cancelled", f"{od.symbol} {od.side} @ {od.price}: {why}")
        self.sim.cancelled.clear()
        if changed or self.pending:
            self._save(accts)
        else:
            self.journal.db.commit()
        return self.messages

    def drain(self, now_ms: int, backfill=candles_1m) -> list[str] | None:
        """Process everything buffered (and any gap before it). Returns alerts sent; None if the run holds the lock
        (the buffer is kept and applied once the run is done)."""
        with desk_lock(self.cfg.root, blocking=False) as ok:
            if not ok:
                return None
            bars = {}
            for sym in self.symbols:
                start = self.covered_from(sym, now_ms)
                bk = self.buckets.get(sym, {})
                secs = sorted(k for k in bk if k >= start and k + 1000 <= now_ms)   # only finished seconds
                rows = []
                first = secs[0] if secs else now_ms // 1000 * 1000
                if first - start > 2000:                       # gap (startup, disconnect): fill it from 1m candles
                    try:
                        for t, o, h, l, c in backfill(sym.split("/")[0], start, first // 60_000 * 60_000):
                            rows.append([t, o, h, l, c, 60_000])
                    except Exception as e:  # noqa: BLE001
                        log.warning("backfill %s: %s", sym, e)
                        continue                               # keep the buffer; try again next time
                    if rows:
                        secs = [k for k in secs if k >= rows[-1][0] + 60_000]
                    elif first - start > 60_000:
                        continue                               # no candles yet for the gap; don't skip over it
                if secs:
                    o, c = bk[secs[0]][0], bk[secs[-1]][3]
                    rows.append([secs[0], o, max(bk[k][1] for k in secs), min(bk[k][2] for k in secs), c,
                                 secs[-1] + 1000 - secs[0]])
                for k in [k for k in bk if k + 1000 <= now_ms]:
                    del bk[k]
                if rows:
                    bars[sym] = rows
            self.messages = []
            accts = self._load()
            if bars:
                self.apply(bars, accts)
            self.check_risk(accts, now_ms)
            self.refresh_levels()
            return self.messages

    # --- schedule: the scan the moment a 15m candle closes; news + live checks every couple of minutes --------
    def schedule(self, now_s: float, start=None):
        start = start or start_intraday
        w = self.cfg.raw.get("watcher") or {}
        if not w.get("trigger_runs", True):
            return None
        close_delay = float(w.get("close_delay_s", 5))
        bar_close = now_s // 900 * 900
        if now_s - bar_close >= close_delay and getattr(self, "_last_close", None) != bar_close:
            self._last_close = bar_close            # full run: replay, scan the just-closed 15m (and 4h) candle
            self._last_live = now_s
            return "full" if start() else None
        every = float(w.get("live_every_s", 120))
        if now_s - getattr(self, "_last_live", now_s) >= every:
            self._last_live = now_s                 # live run: news screen, news exits, event-driven Trade Manager
            return "live" if start() else None
        if not hasattr(self, "_last_live"):
            self._last_live = now_s
        return None

    # --- websocket loop ----------------------------------------------------------------------------
    async def run(self, flush_s: float = 10.0):
        import websockets
        coins = {s.split("/")[0]: s for s in self.symbols}
        self.refresh_levels()
        backoff = 1
        while True:
            try:
                async with websockets.connect(WS, ping_interval=None, max_size=2**22) as ws:
                    for c in coins:
                        await ws.send(json.dumps({"method": "subscribe", "subscription": {"type": "trades", "coin": c}}))
                    backoff, last_flush, last_ping, last_beat, busy_until = 1, 0.0, time.time(), 0.0, 0.0
                    self.refresh_levels()
                    while True:
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=20)
                        except asyncio.TimeoutError:
                            raw = None
                        hit = False
                        if raw:
                            m = json.loads(raw)
                            if m.get("channel") == "trades":
                                for t in m["data"]:
                                    sym = coins.get(t["coin"])
                                    if sym:
                                        hit |= self.on_trade(sym, float(t["px"]), int(t["time"]))
                        now = time.time()
                        if now - last_ping > 30:
                            await ws.send(json.dumps({"method": "ping"}))
                            last_ping = now
                        if now > busy_until and (hit or now - last_flush > flush_s):
                            if hit:                        # let the crossing second finish, then apply it
                                await asyncio.sleep(1.05)
                            msgs = self.drain(int(time.time() * 1000))
                            if msgs is None:               # the 15-minute run is working: try again shortly
                                busy_until = time.time() + 5
                            for msg in msgs or []:
                                log.info(msg)
                            last_flush = time.time()
                        self.schedule(now)
                        if now - last_beat > 60:
                            from .health import _write
                            _write(self.cfg.root, "watcher", {"alive": int(now * 1000), "coins": len(coins)})
                            last_beat = now
            except Exception as e:  # noqa: BLE001 - reconnect with backoff; the gap is backfilled on the next drain
                log.warning("watcher stream: %s: %s (reconnecting in %ss)", type(e).__name__, e, backoff)
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, 60)


def start_intraday(sh=None) -> bool:
    """Start the intraday job now (systemd oneshot; merges with a run already going)."""
    import subprocess
    import sys
    if not sys.platform.startswith("linux") and sh is None:
        return False
    cmd = ["sudo", "-n", "systemctl", "start", "--no-block", "crypto-desk-intraday.service"]
    try:
        r = (sh or (lambda c: subprocess.run(c, capture_output=True, timeout=30).returncode))(cmd)
        return r == 0
    except Exception:  # noqa: BLE001
        return False


def catch_up(cfg, now_ms: int, backfill=candles_1m) -> list[str]:
    """Called by the 15-minute run (holding the lock): if the watcher is down or behind, process 1-minute candles from
    where it stopped up to the last closed 15-minute bar, so the replay starts at a clean candle boundary."""
    w = Watcher(cfg)
    edge = now_ms // 900_000 * 900_000
    bars = {}
    for sym in w.symbols:
        tu = w._kv(f"tick_until:{sym}")
        if tu is None or tu >= edge:     # never ran, or already covered up to the boundary
            continue
        start = w.covered_from(sym, now_ms)
        rows = [[t, o, h, l, c, 60_000] for t, o, h, l, c in backfill(sym.split("/")[0], start, edge)]
        if rows:
            bars[sym] = rows
    if not bars:
        return []
    w.messages = []
    return w.apply(bars)


def main(cfg):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    asyncio.run(Watcher(cfg).run())
