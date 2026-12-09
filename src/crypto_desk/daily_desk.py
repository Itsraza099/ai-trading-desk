"""Daily trend-following PAPER account: the main strategy since Dec 2026.

Rule (from the pre-declared daily backtest, walk-forward pick): BTC and ETH, half the money each,
LONG while the daily close is above its 200-day simple moving average, otherwise CASH.
- Size at entry: sleeve equity x min(50% / 30-day annualised volatility, 2x).
- Trailing stop: 3 x ATR(20) below the best daily close, only ever tightens. After a stop-out, no re-entry
  until the signal has switched off and back on.
- Kill switch: equity 25% below its peak -> close everything, halt, wait for a manual reset.
- Costs: Hyperliquid taker fee + 3bps slippage on entries and exits, hourly funding from Hyperliquid.

Run it any time (hourly via launchd is the intended setup). Each run: checks stops against the hourly
candles since the last run, charges funding, and once per new daily close (00:00 UTC) applies the rule.
Live public Hyperliquid data only. No keys, no real orders, no AI.
"""
from __future__ import annotations

import json
import logging
import math
import sqlite3
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

from .alerts import Alerter
from .config import Config
from .daily_trend import add_indicators, raw_signal
from .simulator import liquidation_price

log = logging.getLogger(__name__)
DAY_MS, HOUR_MS = 86_400_000, 3_600_000


# ---------------------------------------------------------------------------- data source
class HyperliquidSource:
    """Public Hyperliquid data via ccxt. Read-only. Retries network errors; caches results for its lifetime
    (one source is shared by all accounts in a run, so each price is fetched once)."""

    def __init__(self):
        import ccxt
        self.ex = ccxt.hyperliquid({"enableRateLimit": True, "timeout": 20_000})
        self._cache: dict = {}

    def _get(self, key, fn, *a, **kw):
        import ccxt
        if key in self._cache:
            return self._cache[key]
        for i in range(4):
            try:
                self._cache[key] = out = fn(*a, **kw)
                return out
            except (ccxt.NetworkError, ccxt.ExchangeNotAvailable) as e:
                if i == 3:
                    raise
                log.warning("hyperliquid retry %s: %s", key[0], type(e).__name__)
                time.sleep(2 * (i + 1))

    @staticmethod
    def _frame(rows) -> pd.DataFrame:
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
        df["ts"] = df["ts"].astype("int64")
        return df.set_index(pd.to_datetime(df["ts"], unit="ms", utc=True))

    def daily(self, symbol: str) -> pd.DataFrame:
        return self._frame(self._get(("1d", symbol), self.ex.fetch_ohlcv, symbol, "1d", limit=400))

    def h4(self, symbol: str) -> pd.DataFrame:
        return self._frame(self._get(("4h", symbol), self.ex.fetch_ohlcv, symbol, "4h", limit=200))

    def hourly_since(self, symbol: str, since_ms: int) -> pd.DataFrame:
        return self._frame(self._get(("1h", symbol, since_ms), self.ex.fetch_ohlcv, symbol, "1h", since=since_ms, limit=500))

    def quote(self, symbol: str) -> tuple[float, float]:
        ob = self._get(("ob", symbol), self.ex.fetch_order_book, symbol, limit=5)
        return float(ob["bids"][0][0]), float(ob["asks"][0][0])

    def funding_since(self, symbol: str, since_ms: int) -> list[tuple[int, float]]:
        rows = self._get(("fund", symbol, since_ms), self.ex.fetch_funding_rate_history, symbol, since=since_ms, limit=500)
        return [(int(r["timestamp"]), float(r["fundingRate"])) for r in rows]


# ---------------------------------------------------------------------------- state
@dataclass
class Sleeve:
    pos: int = 0
    qty: float = 0.0
    entry: float = 0.0
    stop: float = 0.0
    liq: float = 0.0
    margin: float = 0.0
    blocked: int = 0
    opened: int = 0
    fees: float = 0.0
    funding: float = 0.0


@dataclass
class State:
    cash: float
    peak: float
    start_ts: int
    start_btc: float = 0.0
    halted: bool = False
    halt_reason: str = ""
    last_check_ts: int = 0
    last_decision_day: str = ""
    last_summary_week: str = ""
    sleeves: dict = field(default_factory=dict)
    ai_block_until: dict = field(default_factory=dict)   # coin -> ts until which the news scout blocks buys
    ai_news_recent: list = field(default_factory=list)   # severe headlines from the last 48h
    ai_seen: list = field(default_factory=list)          # headline keys already screened
    ai_budget_note: str = ""                             # month for which the cap alert was sent

    def sleeve(self, coin: str) -> Sleeve:
        s = self.sleeves.get(coin)
        if isinstance(s, dict):
            s = self.sleeves[coin] = Sleeve(**s)
        if s is None:
            s = self.sleeves[coin] = Sleeve()
        return s


class Store:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
        CREATE TABLE IF NOT EXISTS trades (id INTEGER PRIMARY KEY AUTOINCREMENT, coin TEXT, side INTEGER, qty REAL,
            entry REAL, exit REAL, opened INTEGER, closed INTEGER, reason TEXT, pnl REAL, fees REAL, funding REAL);
        CREATE TABLE IF NOT EXISTS equity (ts INTEGER, equity REAL, hold_btc REAL);
        CREATE TABLE IF NOT EXISTS events (ts INTEGER, kind TEXT, detail TEXT);
        """)

    def load(self) -> State | None:
        r = self.db.execute("SELECT v FROM kv WHERE k='state'").fetchone()
        return State(**json.loads(r["v"])) if r else None

    def save(self, st: State):
        d = asdict(st)
        d["sleeves"] = {k: asdict(v) if isinstance(v, Sleeve) else v for k, v in st.sleeves.items()}
        self.db.execute("INSERT OR REPLACE INTO kv VALUES ('state', ?)", (json.dumps(d),))
        self.db.commit()

    def event(self, ts: int, kind: str, detail: str):
        self.db.execute("INSERT INTO events VALUES (?,?,?)", (ts, kind, detail))
        self.db.commit()


# ---------------------------------------------------------------------------- desk
class DailyDesk:
    def __init__(self, cfg: Config, source=None, alerter: Alerter | None = None, store: Store | None = None,
                 account: str | None = None, ai=None):
        self.cfg = cfg
        base = {k: v for k, v in cfg.raw["daily"].items() if k != "accounts"}
        names = account_names(cfg)
        self.name = account or names[0]
        d = {**base, **((cfg.raw["daily"].get("accounts") or {}).get(self.name) or {})}
        self.p = d
        self.sig = d.get("signal", "sma200")
        self.label = f"{self.sig[3:]}-day average" if self.sig.startswith("sma") else self.sig
        self.coins: dict[str, str] = d["coins"]
        v = cfg.raw["venues"]["hyperliquid"]
        self.taker = v["taker_fee"]
        self.min_notional = v.get("min_notional", 10)
        self.slip = cfg.raw["simulator"]["slippage_bps"] / 1e4
        self.lot = {"BTC": 0.00001, "ETH": 0.0001, **(d.get("lot") or {})}
        self.mmr = {"BTC": 0.0125, "ETH": 0.02, **(d.get("mmr") or {})}
        self.src = source or HyperliquidSource()
        self.alert = alerter or Alerter(cfg.raw.get("alerts", {}), prefix=f"[crypto-desk PAPER {self.name}]")
        path = Path(d.get("db", "data/daily.db"))
        self.store = store or Store(path if path.is_absolute() else cfg.root / path)
        self.ai = (ai or build_ai(cfg)) if d.get("ai") else None
        self._closed_now: list[dict] = []

    # --- helpers ---------------------------------------------------------
    def _equity(self, st: State, mids: dict[str, float]) -> float:
        eq = st.cash
        for c in self.coins:
            s = st.sleeve(c)
            if s.pos:
                eq += s.margin + s.pos * s.qty * (mids[c] - s.entry)
        return eq

    def _close(self, st: State, coin: str, price: float, ts: int, reason: str) -> float:
        s = st.sleeve(coin)
        if reason == "liquidation":
            px, fee, pnl = s.liq, 0.0, -s.margin
        else:
            px = price * (1 - self.slip * s.pos)
            fee = s.qty * px * self.taker
            pnl = s.pos * s.qty * (px - s.entry)
        st.cash += s.margin + pnl - fee
        s.fees += fee
        self.store.db.execute(
            "INSERT INTO trades (coin, side, qty, entry, exit, opened, closed, reason, pnl, fees, funding) "
            "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (coin, s.pos, s.qty, s.entry, px, s.opened, ts, reason, pnl - s.fees - s.funding, s.fees, s.funding))
        self.store.db.commit()
        net = pnl - s.fees - s.funding
        self._closed_now.append({"coin": coin, "side": s.pos, "entry": s.entry, "exit": px, "opened": s.opened,
                                 "closed": ts, "reason": reason, "pnl": round(net, 4), "fees": s.fees,
                                 "funding": s.funding})
        st.sleeves[coin] = Sleeve(blocked=s.pos if reason == "stop" else 0)
        return net

    @staticmethod
    def _fmt(x: float) -> str:
        return f"{x:,.2f}"

    # --- one run ---------------------------------------------------------
    def run(self, now_ms: int | None = None, weekly: bool = True) -> dict:
        now_ms = now_ms or int(time.time() * 1000)
        now = datetime.fromtimestamp(now_ms / 1000, timezone.utc)
        bal = float(self.p.get("starting_balance", 200))
        quotes = {c: self.src.quote(sym) for c, sym in self.coins.items()}
        mids = {c: (b + a) / 2 for c, (b, a) in quotes.items()}
        st = self.store.load()
        first = st is None
        if first:
            st = State(cash=bal, peak=bal, start_ts=now_ms, start_btc=mids.get("BTC", 0.0), last_check_ts=now_ms)
            self.store.event(now_ms, "start", f"paper account opened with {bal} USD")
        report = {"time": now.isoformat(timespec="minutes"), "actions": []}
        self._closed_now = []

        # 1) stops and liquidation against hourly candles since the last run
        for c, sym in self.coins.items():
            s = st.sleeve(c)
            if not s.pos:
                continue
            since = (max(st.last_check_ts, s.opened) // HOUR_MS) * HOUR_MS
            for _, k in self.src.hourly_since(sym, since).iterrows():
                if int(k.ts) + HOUR_MS <= s.opened:
                    continue
                lo, hi, op = float(k.low), float(k.high), float(k.open)
                if (s.pos == 1 and lo <= s.liq) or (s.pos == -1 and hi >= s.liq):
                    net = self._close(st, c, s.liq, int(k.ts), "liquidation")
                    self._notify(st, "LIQUIDATED", f"{c} position liquidated. Net {self._fmt(net)} USD.", report, now_ms)
                    break
                if (s.pos == 1 and lo <= s.stop) or (s.pos == -1 and hi >= s.stop):
                    fill = min(s.stop, op) if s.pos == 1 else max(s.stop, op)
                    stop = s.stop
                    net = self._close(st, c, fill, int(k.ts), "stop")
                    self._notify(st, f"SELL {c} (trailing stop hit)",
                                 f"{c} fell to the stop {self._fmt(stop)}. Sold at ~{self._fmt(fill)}. "
                                 f"Net result {self._fmt(net)} USD. Back in cash until the {self.label} signal resets.",
                                 report, now_ms)
                    break

        # 2) hourly funding since the last run (longs pay positive)
        for c, sym in self.coins.items():
            s = st.sleeve(c)
            if not s.pos:
                continue
            for ts, rate in self.src.funding_since(sym, max(st.last_check_ts, s.opened) + 1):
                if ts > now_ms:
                    continue
                pay = s.pos * s.qty * mids[c] * rate
                s.funding += pay
                st.cash -= pay

        # 2b) AI news scout (headlines only): may block buys or exit on a major confirmed event
        if self.ai:
            self._ai_news(st, quotes, now_ms, report)

        # 3) the daily rule, once per new daily close
        dailies = {c: self.src.daily(sym) for c, sym in self.coins.items()}
        closed = {c: d[d["ts"] + DAY_MS <= now_ms] for c, d in dailies.items()}
        day = min(str(d.index[-1].date()) for d in closed.values())
        if not st.halted and day != st.last_decision_day:
            eq = self._equity(st, mids)
            for c, sym in self.coins.items():
                ind = add_indicators(closed[c])
                r = ind.iloc[-1]
                s = st.sleeve(c)
                if pd.isna(getattr(r, self.sig, float("nan"))) or pd.isna(r.vol30):
                    continue
                w = raw_signal(self.sig, r, s.pos, self.p.get("direction") == "long_flat_short")
                if s.blocked:
                    if w != s.blocked:
                        s.blocked = 0
                    else:
                        w = 0
                bid, ask = quotes[c]
                if s.pos and w != s.pos:
                    net = self._close(st, c, bid if s.pos == 1 else ask, now_ms, "signal")
                    self._notify(st, f"SELL {c} (trend ended)",
                                 f"{c} closed at {self._fmt(r.close)}, below its {self.label} {self._fmt(getattr(r, self.sig))}. "
                                 f"Sold at ~{self._fmt(bid)}. Net result {self._fmt(net)} USD. Now in cash.", report, now_ms)
                    s = st.sleeve(c)
                if w and not s.pos:
                    ok, stop_override = self._ai_entry(st, c, r, closed[c], now_ms, report) if self.ai else (True, None)
                    if ok:
                        self._open(st, c, w, r, quotes[c], eq, now_ms, report, stop_override)
                elif s.pos:
                    new = float(r.close) - s.pos * self.p.get("trail_atr", 3.0) * float(r.atr20)
                    better = new > s.stop if s.pos == 1 else new < s.stop
                    if better:
                        old, s.stop = s.stop, new
                        self._notify(st, f"MOVE STOP {c}",
                                     f"{c} trailing stop raised from {self._fmt(old)} to {self._fmt(new)} "
                                     f"(close {self._fmt(r.close)} - 3 x ATR {self._fmt(r.atr20)}).", report, now_ms)
                    if self.ai:
                        self._ai_position(st, c, r, closed[c], quotes[c], now_ms, report)
            st.last_decision_day = day

        # 3b) AI learning: review closed trades, score old decisions
        if self.ai:
            self._ai_learn(st, mids, now_ms, report)

        # 4) kill switch
        eq = self._equity(st, mids)
        st.peak = max(st.peak, eq)
        ks = self.p.get("kill_switch_drawdown", 0.25)
        if not st.halted and eq <= st.peak * (1 - ks):
            for c in self.coins:
                if st.sleeve(c).pos:
                    b, a = quotes[c]
                    self._close(st, c, b if st.sleeve(c).pos == 1 else a, now_ms, "kill_switch")
            eq = self._equity(st, mids)
            st.halted = True
            st.halt_reason = f"equity {self._fmt(eq)} is {ks:.0%}+ below peak {self._fmt(st.peak)}"
            self._notify(st, "KILL SWITCH: all positions closed, trading halted",
                         st.halt_reason + ". Nothing more happens until you run: uv run crypto-desk daily reset-halt",
                         report, now_ms)

        # 5) weekly summary (first run of each ISO week)
        y, w, _ = now.isocalendar()
        week = f"{y}-W{w:02d}"
        if first:
            st.last_summary_week = week
        elif weekly and week != st.last_summary_week:
            st.last_summary_week = week
            self.alert.send("Weekly summary", self.status_text(st, mids, closed))
            self.store.event(now_ms, "weekly_summary", week)

        hold = bal * mids["BTC"] / st.start_btc if st.start_btc else bal
        self.store.db.execute("INSERT INTO equity VALUES (?,?,?)", (now_ms, eq, hold))
        st.last_check_ts = now_ms
        self.store.save(st)
        report.update(equity=round(eq, 2), hold_btc=round(hold, 2), halted=st.halted, decided_for_day=day)
        return report

    def _open(self, st: State, c: str, w: int, r, quote, eq: float, now_ms: int, report: dict,
              stop_override: float | None = None):
        bid, ask = quote
        px = (ask if w == 1 else bid) * (1 + self.slip * w)
        lev = float(self.p.get("max_leverage", 2.0))           # exposure cap (x of the account, per coin's half)
        mlev = float(self.p.get("margin_leverage", 3.0))       # isolated-margin setting; liquidation sits beyond it
        notional = 0.5 * eq * min(self.p.get("target_vol", 0.5) / max(float(r.vol30), 1e-9), lev)
        qty = math.floor(notional / px / self.lot[c]) * self.lot[c]
        if qty * px < self.min_notional:
            self.store.event(now_ms, "skipped", f"{c} entry {qty * px:.2f} USD below the {self.min_notional} USD minimum")
            return
        margin, fee = qty * px / mlev, qty * px * self.taker
        if margin + fee > st.cash:
            self.store.event(now_ms, "skipped", f"{c} not enough free cash")
            return
        st.cash -= margin + fee
        stop = px - w * self.p.get("trail_atr", 3.0) * float(r.atr20)
        if stop_override is not None and (stop_override - stop) * w > 0 and (px - stop_override) * w > 0:
            stop = stop_override          # the AI may only tighten the stop, never loosen it
        liq = liquidation_price("long" if w == 1 else "short", px, mlev, self.mmr[c])
        if abs(px - stop) > 0.5 * abs(px - liq):    # same rule as the risk layer: stop well before liquidation
            self.store.event(now_ms, "skipped", f"{c} stop too close to liquidation")
            return
        st.sleeves[c] = Sleeve(pos=w, qty=qty, entry=px, stop=stop, liq=liq, margin=margin, opened=now_ms, fees=fee)
        self._notify(st, f"BUY {c}" if w == 1 else f"SHORT {c}",
                     f"{c} closed at {self._fmt(r.close)}, above its {self.label} {self._fmt(getattr(r, self.sig))}. "
                     f"Paper-bought {qty:g} {c} at ~{self._fmt(px)} ({self._fmt(qty * px)} USD, "
                     f"{qty * px / eq:.2f}x of account). Trailing stop {self._fmt(stop)}.", report, now_ms)

    def _notify(self, st: State, subject: str, body: str, report: dict, ts: int):
        report["actions"].append(subject)
        self.store.event(ts, subject.split(" ")[0].lower(), body)
        self.alert.send(subject, body)

    # --- status ----------------------------------------------------------
    def status_text(self, st: State | None = None, mids=None, closed=None) -> str:
        st = st or self.store.load()
        if st is None:
            return "No daily paper account yet. Run: uv run crypto-desk daily run"
        if mids is None:
            mids = {c: sum(self.src.quote(sym)) / 2 for c, sym in self.coins.items()}
        if closed is None:
            now_ms = int(time.time() * 1000)
            closed = {c: (d := self.src.daily(sym))[d["ts"] + DAY_MS <= now_ms] for c, sym in self.coins.items()}
        bal = float(self.p.get("starting_balance", 200))
        eq = self._equity(st, mids)
        hold = bal * mids["BTC"] / st.start_btc if st.start_btc else bal
        since = datetime.fromtimestamp(st.start_ts / 1000, timezone.utc).strftime("%Y-%m-%d")
        lines = [f"[{self.name}] daily trend paper account (since {since}), rule: long while daily close > {self.label}, else cash.",
                 f"Equity {self._fmt(eq)} USD ({(eq / bal - 1) * 100:+.1f}%) vs holding BTC {self._fmt(hold)} USD "
                 f"({(hold / bal - 1) * 100:+.1f}%). Peak {self._fmt(st.peak)}. Cash {self._fmt(st.cash)}.",
                 "HALTED: " + st.halt_reason if st.halted else
                 f"Kill switch at {self._fmt(st.peak * (1 - self.p.get('kill_switch_drawdown', 0.25)))} USD."]
        for c in self.coins:
            s = st.sleeve(c)
            r = add_indicators(closed[c]).iloc[-1]
            ma = getattr(r, self.sig)
            gap = (ma / r.close - 1) * 100
            if s.pos:
                upnl = s.pos * s.qty * (mids[c] - s.entry)
                lines.append(f"{c}: LONG {s.qty:g} @ {self._fmt(s.entry)}, now {self._fmt(mids[c])}, P/L {upnl:+.2f} USD, "
                             f"stop {self._fmt(s.stop)} ({(s.stop / mids[c] - 1) * 100:+.1f}%). "
                             f"Sells if a daily close is below the {self.label} {self._fmt(ma)}.")
            else:
                why = " (waiting for the signal to reset after a stop)" if s.blocked else ""
                lines.append(f"{c}: CASH{why}. Last close {self._fmt(r.close)}, {self.label} {self._fmt(ma)}: "
                             f"buys if a daily close is above it ({gap:+.1f}% from the last close).")
        if self.ai:
            sp = self.ai.desk.client.spend_summary()
            mem = self.ai.memory
            now_ms = int(time.time() * 1000)
            blocks = {c: t for c, t in st.ai_block_until.items() if t > now_ms}
            lines.append(f"AI ({sp['mode']}): spent {sp['spent_usd']:.2f} of {sp['cap_usd']:.2f} USD this month. "
                         f"Track record: {mem.accuracy_text(self.name)}. Lessons: "
                         f"{len(mem.lessons('proposed'))} waiting for approval, {len(mem.lessons('approved'))} approved."
                         + (" News block on: " + ", ".join(blocks) if blocks else ""))
        return "\n".join(lines)

    # --- AI hooks (ai_sma200 account) ---------------------------------------------
    def _ai_fail(self, st: State, e: Exception, now_ms: int, report: dict):
        from .ai.client import BudgetExceeded
        if isinstance(e, BudgetExceeded):
            month = datetime.fromtimestamp(now_ms / 1000, timezone.utc).strftime("%Y-%m")
            if st.ai_budget_note != month:
                st.ai_budget_note = month
                self._notify(st, "AI CAP REACHED", f"{e}. This account follows the plain rule until next month.",
                             report, now_ms)
        else:
            self.store.event(now_ms, "ai_error", str(e))

    def _charts(self, c: str, closed_c: pd.DataFrame, now_ms: int) -> tuple[dict, list[bytes], str | None]:
        from .ai.agents import chart_features
        from .ai.charts import chart_set
        h4 = None
        if hasattr(self.src, "h4"):
            try:
                h4 = self.src.h4(self.coins[c])
                h4 = h4[h4["ts"] + 4 * HOUR_MS <= now_ms]
            except Exception:  # noqa: BLE001
                h4 = None
        feats = chart_features(closed_c, h4)
        imgs = chart_set(c, closed_c, h4) if self.ai.images else []
        path = None
        if imgs:
            d = self.ai.charts_dir
            d.mkdir(parents=True, exist_ok=True)
            path = str(d / f"{self.name}_{c}_{now_ms}.png")
            Path(path).write_bytes(imgs[0])
        return feats, imgs, path

    def _news_for(self, st: State, c: str) -> list[dict]:
        return [{"title": x["title"], "source": x["source"], "severity": x["severity"]}
                for x in st.ai_news_recent if c in x.get("coins", [])][:5]

    def _ai_entry(self, st: State, c: str, r, closed_c, now_ms: int, report: dict) -> tuple[bool, float | None]:
        mem, desk = self.ai.memory, self.ai.desk
        price = float(r.close)
        if st.ai_block_until.get(c, 0) > now_ms:
            mem.record(self.name, c, "news", "entry", "veto", price, {"reason": "news block"}, ts=now_ms)
            self._notify(st, f"AI SKIP BUY {c} (news)", f"The rule wants to buy {c}, but buys are paused after "
                         f"major news: {self._news_for(st, c)[:1]}. Re-checked next daily close.", report, now_ms)
            return False, None
        try:
            feats, imgs, path = self._charts(c, closed_c, now_ms)
            rule_stop = price - self.p.get("trail_atr", 3.0) * float(r.atr20)
            lessons, track = mem.approved_lessons_text(), mem.accuracy_text(self.name)
            a = desk.entry_review(c, feats, rule_stop, imgs, self._news_for(st, c), lessons, track)
            mem.record(self.name, c, "analyst", "entry", a["decision"], price, a, path, ts=now_ms)
            if a["decision"] == "veto":
                self._notify(st, f"AI VETO BUY {c}", f"Chart analyst: {a['reasons']}\nChart read: {a['chart_read']}",
                             report, now_ms)
                return False, None
            ch = desk.challenge(c, feats, self._news_for(st, c))
            mem.record(self.name, c, "challenger", "entry", "veto" if ch["severity"] == "serious" else "approve",
                       price, ch, path, ts=now_ms)
            if ch["severity"] == "serious":
                self._notify(st, f"AI VETO BUY {c} (challenger)", "Risk challenger: " + "; ".join(ch["objections"]),
                             report, now_ms)
                return False, None
            stop = a.get("suggested_stop") if a["decision"] == "tighten_stop" else None
            return True, stop
        except Exception as e:  # noqa: BLE001 - AI trouble never blocks the plain rule
            self._ai_fail(st, e, now_ms, report)
            return True, None

    def _ai_position(self, st: State, c: str, r, closed_c, quote, now_ms: int, report: dict):
        s = st.sleeve(c)
        if not s.pos:
            return
        mem, desk = self.ai.memory, self.ai.desk
        try:
            feats, imgs, path = self._charts(c, closed_c, now_ms)
            a = desk.position_review(c, feats, s.entry, s.stop, imgs, self._news_for(st, c),
                                     mem.approved_lessons_text(), mem.accuracy_text(self.name))
        except Exception as e:  # noqa: BLE001
            self._ai_fail(st, e, now_ms, report)
            return
        mem.record(self.name, c, "analyst", "position", a["action"], float(r.close), a, path, ts=now_ms)
        bid = quote[0]
        if a["action"] == "tighten_stop" and a.get("new_stop") and s.stop < a["new_stop"] < bid:
            old, s.stop = s.stop, float(a["new_stop"])
            self._notify(st, f"AI TIGHTEN STOP {c}", f"Stop raised from {self._fmt(old)} to {self._fmt(s.stop)}. "
                         f"Chart analyst: {a['reasons']}", report, now_ms)
        elif a["action"] == "exit":
            net = self._close(st, c, bid, now_ms, "ai_exit")
            self._notify(st, f"AI EXIT {c}", f"Chart analyst closed {c} early at ~{self._fmt(bid)}: {a['reasons']}. "
                         f"Net {self._fmt(net)} USD.", report, now_ms)

    def _ai_news(self, st: State, quotes: dict, now_ms: int, report: dict):
        from .ai.news import sev10, _norm, decide
        mem, desk = self.ai.memory, self.ai.desk
        try:
            items = self.ai.feed.fetch(now_ms)
            seen = set(st.ai_seen)
            new = [x for x in items if _norm(x["title"])[:80] not in seen]
            scored = desk.screen_headlines(new) if new else []
        except Exception as e:  # noqa: BLE001
            self._ai_fail(st, e, now_ms, report)
            return
        st.ai_seen = (st.ai_seen + [_norm(x["title"])[:80] for x in new])[-500:]
        st.ai_news_recent = [x for x in st.ai_news_recent if now_ms - x["scored_ts"] < 48 * HOUR_MS] + \
            [{**x, "scored_ts": now_ms} for x in scored if sev10(x) >= 4]
        act = decide(st.ai_news_recent, now_ms)
        for c in self.coins:
            until = act["block_until"].get(c, 0)
            if until > st.ai_block_until.get(c, 0):
                was_blocked = st.ai_block_until.get(c, 0) > now_ms
                st.ai_block_until[c] = until
                ev = next((e for e in act["events"] if c in e["coins"] and e["confirmed"]), {})
                mem.record(self.name, c, "news", "news", "block_buys", float(sum(quotes[c]) / 2), ev, ts=now_ms)
                if not was_blocked:
                    self._notify(st, f"AI NEWS: buys of {c} paused",
                                 f"{ev.get('source')}: {ev.get('title')} (severity {ev.get('severity')}, also in "
                                 f"{ev.get('also_in') or 'official source'}). No new {c} buys until "
                                 f"{datetime.fromtimestamp(until / 1000, timezone.utc):%d %b %H:%M} UTC.", report, now_ms)
            if c in act["exit"] and st.sleeve(c).pos:
                bid = quotes[c][0]
                net = self._close(st, c, bid, now_ms, "news_exit")
                mem.record(self.name, c, "news", "news", "exit", bid, {"why": act["exit"][c]}, ts=now_ms)
                self._notify(st, f"AI NEWS EXIT {c}", f"Closed {c} at ~{self._fmt(bid)} on major confirmed news: "
                             f"{act['exit'][c]}. Net {self._fmt(net)} USD.", report, now_ms)

    def _ai_learn(self, st: State, mids: dict, now_ms: int, report: dict):
        mem, desk = self.ai.memory, self.ai.desk
        for t in self._closed_now:
            try:
                decs = [d for d in mem.recent(self.name, 20) if d["coin"] == t["coin"] and d["ts"] >= t["opened"] - DAY_MS]
                rv = desk.review_trade(t, decs)
            except Exception as e:  # noqa: BLE001
                self._ai_fail(st, e, now_ms, report)
                continue
            mem.add_review(self.name, t["coin"], t, rv)
            if rv.get("lesson"):
                lid = mem.lessons("proposed")[-1]["id"]
                self._notify(st, f"LESSON PROPOSED #{lid}",
                             f"{t['coin']} trade closed ({t['reason']}, net {t['pnl']:+.2f} USD). Cause: {rv['cause']}.\n"
                             f"Lesson: {rv['lesson']}\n"
                             + (f"Suggested rule change: {rv['rule_change']}\n" if rv.get("rule_change") else "")
                             + f"Approve with: uv run crypto-desk ai approve {lid}  (or: ai reject {lid})",
                             report, now_ms)
        mem.evaluate(now_ms, mids, self.ai.eval_days)

    def reset_halt(self):
        st = self.store.load()
        if st:
            mids = {c: sum(self.src.quote(sym)) / 2 for c, sym in self.coins.items()}
            st.halted, st.halt_reason, st.peak = False, "", self._equity(st, mids)
            self.store.save(st)
            self.store.event(int(time.time() * 1000), "reset_halt", "halt cleared by the owner")


@dataclass
class AIBundle:
    desk: object
    memory: object
    feed: object
    charts_dir: Path
    eval_days: float = 7
    images: bool = True


def build_ai(cfg: Config) -> AIBundle:
    from .ai.agents import AIDesk
    from .ai.client import AIClient
    from .ai.memory import Memory
    from .ai.news import HeadlineFeed
    a = cfg.raw.get("ai") or {}
    root = cfg.root / "data"
    root.mkdir(parents=True, exist_ok=True)
    from .alerts import Alerter
    al = Alerter(cfg.raw.get("alerts", {}), prefix="[crypto-desk AI]")
    client = AIClient(a, root / "ai_usage.db", notify=al.send)
    return AIBundle(desk=AIDesk(client, a.get("models") or {}), memory=Memory(root / "ai_memory.db"),
                    feed=HeadlineFeed((a.get("news") or {}).get("sources"), (a.get("news") or {}).get("max_age_h", 6),
                                      enabled=(a.get("news") or {}).get("enabled", True)),
                    charts_dir=root / "charts", eval_days=a.get("eval_days", 7), images=a.get("chart_images", True))


def account_names(cfg: Config) -> list[str]:
    return list((cfg.raw["daily"].get("accounts") or {"main": {}}).keys())


def run_all(cfg: Config, source=None, alerter: Alerter | None = None, now_ms: int | None = None,
            stores: dict | None = None) -> dict:
    """Run every daily account, then send ONE weekly summary comparing them (first run of each ISO week)."""
    now_ms = now_ms or int(time.time() * 1000)
    source = source or HyperliquidSource()          # one shared, cached source for all accounts
    desks = [DailyDesk(cfg, source, alerter, (stores or {}).get(n), account=n) for n in account_names(cfg)]
    reports = {}
    for d in desks:
        try:
            reports[d.name] = d.run(now_ms, weekly=False)
        except Exception as e:  # noqa: BLE001 - one account failing must not stop the others
            log.exception("daily account %s failed", d.name)
            reports[d.name] = {"error": str(e)}
    main = desks[0]
    st = main.store.load()
    y, w, _ = datetime.fromtimestamp(now_ms / 1000, timezone.utc).isocalendar()
    week = f"{y}-W{w:02d}"
    if st and st.last_summary_week != week:
        texts = [d.status_text() for d in desks]
        (alerter or Alerter(cfg.raw.get("alerts", {}), prefix="[crypto-desk PAPER]")).send(
            "Weekly summary (all daily accounts)", "\n\n".join(texts))
        for d in desks:
            s2 = d.store.load()
            if s2:
                s2.last_summary_week = week
                d.store.save(s2)
        main.store.event(now_ms, "weekly_summary", week)
    return reports


# ---------------------------------------------------------------------------- schedule (launchd)
LABEL = "com.cryptodesk.daily"


def plist_path() -> Path:
    return Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"


def plist_xml(root: Path, uv: str, label: str = LABEL, command: tuple = ("daily", "run"), interval: int = 3600,
              logname: str = "daily.log", minutes: tuple | None = None) -> str:
    """launchd job. Clock-based (StartCalendarInterval) rather than StartInterval: interval timers proved
    unreliable on this Mac (they only fired on load), while calendar entries fire on time and once on wake."""
    log = root / "data" / "logs" / logname
    args = "".join(f"<string>{a}</string>" for a in command)
    minutes = minutes or ((1, 16, 31, 46) if interval <= 900 else (5,))
    cal = "".join(f"<dict><key>Minute</key><integer>{m}</integer></dict>" for m in minutes)
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>{label}</string>
  <key>ProgramArguments</key>
  <array>
    <string>{uv}</string><string>run</string><string>--directory</string><string>{root}</string>
    <string>crypto-desk</string>{args}
  </array>
  <key>StartCalendarInterval</key><array>{cal}</array>
  <key>RunAtLoad</key><true/>
  <key>StandardOutPath</key><string>{log}</string>
  <key>StandardErrorPath</key><string>{log}</string>
</dict>
</plist>
"""
