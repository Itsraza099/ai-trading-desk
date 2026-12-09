"""Intraday swing PAPER accounts (day trading: hours to a day, long and short, leverage from risk-based sizing).

Runs every 15 minutes (launchd job com.cryptodesk.intraday). Each run:
  1. live Hyperliquid public data (15m / 1h / 4h / 1d candles, order book, funding)
  2. replays the closed 15m candles since the last run against open positions and resting limit orders
     (stops, partial take-profit at 1.5R + breakeven, trailing stop, time exit 24h or 72h for the 4h breakout, liquidation), plus funding
  3. risk state + kill switch
  4. scans the latest closed candles for the configured setups (default: id_flush on BTC, id_donchian4h at each 4h
     close on all coins; intraday.setup_symbols limits a setup to some coins) and,
     per account, plans the trade (planner.intraday_plan), runs the AI chart review (AI accounts only), sizes it in
     the risk layer, and places a maker limit order in the paper simulator
  5. Telegram alerts for orders, fills, exits, kill switch; AI learning (trade reviews, decisions scored after 24h)

Accounts (config `intraday.accounts`): id_plain = rules only (the control group), id_ai = same candidates through
the AI chart analyst. Paper only. No keys. No real orders.
"""
from __future__ import annotations

import json
import logging
import time
from datetime import datetime, timezone
from pathlib import Path

from .alerts import Alerter
from .config import Config
from .context import ContextBuilder, store_brief
from .filters import FilterStore, blocked_by
from .shadow import Shadow
from .feed import MarketFeed, Snapshot
from .journal import Journal
from .planner import intraday_plan, range_plan
from .pricefmt import px
from .risk import RiskManager
from .scanner import Scanner, compute_features
from .simulator import Fill, Order, PaperExchange, Position

log = logging.getLogger(__name__)
BAR_MS = 900_000
SETUP_NAMES = {"id_flush": "liquidation flush", "id_failed_break": "failed breakout", "id_pullback": "trend pullback",
               "id_asia_break": "Asia-range breakout", "id_donchian4h": "4h breakout", "id_range": "range bounce"}
DEFAULT_SETUPS = ["id_flush", "id_donchian4h"]


class IntradayDesk:
    def __init__(self, cfg: Config, feed=None, journal: Journal | None = None, alerter: Alerter | None = None,
                 ai=None, context=None, news_hub=None, calendar=None):
        self.cfg = cfg
        p = cfg.raw["intraday"]
        self.p = p
        # intraday.extra_symbols: coins only the intraday desk trades (the daily desk keeps cfg.symbols)
        self.symbols = list(cfg.symbols) + [x for x in p.get("extra_symbols") or [] if x not in cfg.symbols]
        self.feed = feed or MarketFeed(self.symbols, p.get("timeframes", ["15m", "1h", "4h", "1d"]),
                                       p.get("candle_limit", 400), cfg.exchange)
        path = Path(p.get("db", "data/intraday.db"))
        self.journal = journal or Journal(path if path.is_absolute() else cfg.root / path)
        self.journal.db.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)")
        s = cfg.sim
        self.sim = PaperExchange(s["maker_fee"], s["taker_fee"], s["slippage_bps"], s["funding_hours_utc"])
        self.scanner = Scanner({**cfg.scanner, "playbooks": p.get("setups", DEFAULT_SETUPS)})
        self.entry = p.get("entry", "limit")
        self.bal = float(p.get("starting_balance", 200))
        self.accounts, self.risk, self.profiles, self.ai_accounts = {}, {}, {}, set()
        # ai_from: this account reuses another account's AI verdicts on the same setup (no extra AI calls),
        # so e.g. id_aggr vs id_ai differs only in sizing. Source accounts are processed first.
        self.ai_from: dict[str, str] = {}
        # accounts.<name>.setups: the setups this account trades (default: the main intraday.setups). The experimental
        # Range (AI) account trades only id_range, and the main accounts never see id_range candidates.
        self.acct_setups: dict[str, set] = {}
        self.experimental: set[str] = set()
        self._gate_cache: dict = {}
        self._manage_cache: dict = {}
        accts = sorted(p["accounts"].items(), key=lambda kv: bool(kv[1].get("ai_from")))
        for name, a in accts:
            prof = cfg.risk_profile(a.get("risk_profile", "intraday_standard"))
            self.profiles[name] = prof.name
            acct = self.journal.load_account(name, self.bal)
            acct.orders = [Order(**o) for o in self._kv(f"orders:{name}", [])]
            self.accounts[name] = acct
            self.risk[name] = RiskManager(prof, s["taker_fee"], s["slippage_bps"], s["maker_fee"], s.get("min_notional", 0))
            if a.get("ai") or a.get("ai_from"):
                self.ai_accounts.add(name)
            if a.get("ai_from"):
                self.ai_from[name] = a["ai_from"]
            self.acct_setups[name] = set(a.get("setups") or p.get("setups", DEFAULT_SETUPS))
            if a.get("experimental"):
                self.experimental.add(name)
        self.alert = alerter or Alerter(cfg.raw.get("alerts", {}), prefix="[crypto-desk PAPER intraday]")
        self.ai = (ai or build_intraday_ai(cfg)) if self.ai_accounts else None
        self.prices: dict[str, float] = {}
        self.shadow = Shadow(self.journal.db, s["maker_fee"], s["taker_fee"], s["slippage_bps"])
        from .decision_review import DecisionReviewer
        self.reviewer = DecisionReviewer(self.journal.db, p.get("decision_review") or {})
        from .learning import Learner
        self.learner = Learner(self.journal.db, cfg.root)
        self.shadow_scanner = Scanner({**cfg.scanner, "playbooks": p.get("setups", DEFAULT_SETUPS),
                                       "chaos_atr_pct": 1e9, "max_spread_bps": 1e9, "vol_mode": "fixed"})
        self.context = context or ContextBuilder(cfg.raw, fetch=p.get("brief_fetch", True))
        self.filters = FilterStore(cfg.root / "data" / "filters.json")
        from .ai.news import HeadlineFeed, MacroCalendar, NewsArchive, NewsHub
        a = cfg.raw.get("ai") or {}
        self.news_hub = news_hub if news_hub is not None else (
            NewsHub(cfg.root / "data" / "news_hub.json",
                    HeadlineFeed((a.get("news") or {}).get("sources"), (a.get("news") or {}).get("max_age_h", 6),
                                 enabled=(a.get("news") or {}).get("enabled", True)),
                    min_interval_min=float((a.get("news") or {}).get("intraday_every_min", 30)),
                    archive=NewsArchive(cfg.root / "data" / "news_archive.db")) if self.ai_accounts else None)
        self.calendar = calendar if calendar is not None else (
            MacroCalendar(cfg.root / "data" / "calendar.json") if p.get("macro_calendar", True) else None)
        self.news: list = []
        self.news_act: dict = {"block": {}, "close": {}, "size_factor": 1.0, "events": []}
        self.macro: list = []

    def _coin_allowed(self, playbook: str, symbol: str) -> bool:
        """intraday.setup_symbols restricts a setup to some coins (e.g. flush fade on BTC only)."""
        only = (self.p.get("setup_symbols") or {}).get(playbook)
        return playbook == "stand_aside" or not only or symbol.split("/")[0] in only

    # --- small persistence helpers --------------------------------------------------
    def _kv(self, k: str, default=None):
        r = self.journal.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else default

    def _set(self, k: str, v):
        self.journal.db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (k, json.dumps(v, default=str)))
        self.journal.db.commit()

    def _say(self, account: str, subject: str, body: str, summary: dict):
        summary["actions"].append(f"[{account}] {subject}")
        self.journal.log_event(account, subject.split(" ")[0].lower(), body)
        tag = f"{account} EXPERIMENTAL" if account in self.experimental else account
        self.alert.send(f"[{tag}] {subject}", body)

    def _targets(self, playbook: str) -> list[str]:
        return [n for n in self.accounts if playbook in self.acct_setups[n]]

    # --- fills ---------------------------------------------------------------------
    def _record(self, fills: list[Fill], summary: dict):
        for f in fills:
            p = f.position
            if p.trade_id:
                self.journal.close_trade(f)
            self._say(p.account, f"CLOSED {p.side.upper()} {p.symbol.split('/')[0]} ({f.reason})",
                      f"Exit ~{px(f.exit_price)}, entry {px(p.entry)}. Net {f.net_pnl:+.2f} USD "
                      f"(incl. {p.partial_pnl:+.2f} taken at the first target).", summary)
            if self.ai and p.account in self.ai_accounts and p.account not in self.ai_from:
                self._ai_review(p, f, summary)   # mirrored accounts share the source's lessons

    def live_cycle(self, now_ms: int | None = None) -> dict:
        """Live checks between the 15-minute runs (started by the watcher every couple of minutes): screen new
        headlines, act on 6+/10 news at once, and let the Trade Manager review AI positions when something happens.
        No scanning and no new entries here: those stay on closed 15-minute candles."""
        now_ms = now_ms or int(time.time() * 1000)
        summary = {"time": datetime.fromtimestamp(now_ms / 1000, timezone.utc).isoformat(timespec="minutes"),
                   "mode": "live", "actions": [], "errors": [], "accounts": {}}
        self._manage_cache = {}
        held = {p.symbol for a in self.accounts.values() for p in a.positions}
        snaps = {}
        for sym in sorted(held):
            try:
                snaps[sym] = self.feed.snapshot(sym)
                self.prices[sym] = snaps[sym].last
            except Exception as e:  # noqa: BLE001
                summary["errors"].append(f"{sym}: {type(e).__name__}")
        self.macro = self._macro(now_ms)
        self.news = self._news(now_ms, summary)
        self._news_actions(snaps, now_ms, summary)
        self._watcher_reviews(summary)
        if self.ai and snaps:
            ev = self._manage_events(snaps, now_ms)
            if ev:
                summary["manager_events"] = [f"{n}: {w}" for (n, _), w in ev.items()]
            self._manage(snaps, now_ms, summary, ev)
        self._drain(summary)
        for name, acct in self.accounts.items():
            self.journal.save_account(acct, self.profiles[name])
            self._set(f"orders:{name}", [o.__dict__ for o in acct.orders])
            summary["accounts"][name] = {"open": len(acct.positions), "orders": len(acct.orders)}
        return summary

    def _watcher_reviews(self, summary: dict):
        """Trades the real-time watcher closed since the last run: alerts went out already; add the AI post-trade review."""
        pending = self._kv("watcher_reviews", [])
        if not pending:
            return
        self._set("watcher_reviews", [])
        for x in pending:
            p = Position(**x["position"])
            summary["actions"].append(f"[{p.account}] closed by the watcher ({x['reason']})")
            if self.ai and p.account in self.ai_accounts and p.account not in self.ai_from:
                self._ai_review(p, Fill(p, x["exit_price"], x["reason"], x["ts"], x["exit_fee"], x["gross_pnl"]), summary)

    def _drain(self, summary: dict):
        for od, pos in self.sim.filled:
            self.journal.open_trade(pos, od.playbook, od.meta.get("decision_id"))
            self._say(od.account, f"FILLED {pos.side.upper()} {pos.symbol.split('/')[0]}",
                      f"{pos.qty:g} @ {px(pos.entry)} ({pos.leverage:g}x margin). Stop {px(pos.stop)}, "
                      f"first target {px(pos.tp1)}, liquidation {px(pos.liq)}.", summary)
        for od, why in self.sim.cancelled:
            self.journal.log_event(od.account, "order_cancelled", f"{od.symbol} {od.side} @ {od.price}: {why}")
        self.sim.filled.clear()
        self.sim.cancelled.clear()

    # --- one run ---------------------------------------------------------------------
    def cycle(self, now_ms: int | None = None) -> dict:
        now_ms = now_ms or int(time.time() * 1000)
        now = datetime.fromtimestamp(now_ms / 1000, timezone.utc)
        summary = {"time": now.isoformat(timespec="minutes"), "actions": [], "setups": [], "errors": [], "accounts": {}}
        self._gate_cache, self._manage_cache = {}, {}
        snaps: dict[str, Snapshot] = {}
        for sym in self.symbols:
            try:
                snaps[sym] = self.feed.snapshot(sym)
                self.prices[sym] = snaps[sym].last
            except Exception as e:  # noqa: BLE001
                summary["errors"].append(f"{sym}: {type(e).__name__}")
        if not snaps:
            return summary

        # 1) replay closed 15m candles since the last run (first run: none)
        for sym, snap in snaps.items():
            closed = snap.candles["15m"].iloc[:-1]
            last = self._kv(f"last15:{sym}")
            new = closed[closed["ts"] > last] if last is not None else closed.tail(0)
            tu = self._kv(f"tick_until:{sym}")
            if tu:                       # the real-time watcher (watcher.py) already applied these, second by second
                new = new[new["ts"] >= tu]
            for acct in self.accounts.values():
                for _, c in new.iterrows():
                    fills = self.sim.on_candle(acct, sym, c.open, c.high, c.low, c.close, int(c.ts), BAR_MS)
                    self._drain(summary)          # journal limit fills first (a fill can be stopped in the same bar)
                    self._record(fills, summary)
                self.sim.apply_funding(acct, sym, snap.funding_rate, snap.last, now)
            if len(closed):
                self._set(f"last15:{sym}", int(closed["ts"].iloc[-1]))

        self._watcher_reviews(summary)
        self._range_breaks(snaps, summary)

        # 2) risk state + kill switch
        for name, acct in self.accounts.items():
            if self.risk[name].update_state(acct, acct.equity(self.prices), now):
                self.sim.cancel_orders(acct, None, "kill_switch")
                for snap in snaps.values():
                    self._record(self.sim.flatten(acct, snap.symbol, snap.bid, snap.ask, snap.ts, "kill_switch"), summary)
                self._drain(summary)
                self._say(name, "KILL SWITCH", acct.halt_reason + ". Halted until: uv run crypto-desk intraday reset-halt "
                          f"--account {name}", summary)

        # 3) context feeds: macro calendar (both accounts' blackout), news (AI account), shadow scoring
        self.macro = self._macro(now_ms)
        self.news = self._news(now_ms, summary)
        self._news_actions(snaps, now_ms, summary)
        try:
            self.shadow.evaluate({s: sn.candles["15m"].iloc[:-1] for s, sn in snaps.items()}, now_ms)
        except Exception as e:  # noqa: BLE001
            summary["errors"].append(f"shadow: {type(e).__name__}")

        # 4) trade manager: hourly review of the AI account's open positions
        if self.ai:
            self._manage(snaps, now_ms, summary)

        # 5) scan the latest closed 15m bar once
        for sym, snap in snaps.items():
            bar = int(snap.candles["15m"]["ts"].iloc[-2]) if len(snap.candles["15m"]) > 1 else 0
            if self._kv(f"scanned:{sym}") == bar:
                continue
            self._set(f"scanned:{sym}", bar)
            extra = {}
            if snap.funding_rate is not None:
                extra["funding_8h"] = snap.funding_rate * 8 / self.cfg.sim.get("funding_period_h", 8)
            setups = [s for s in self.scanner.scan(snap, extra) if self._coin_allowed(s.playbook, sym)]
            aside = [s for s in setups if s.playbook == "stand_aside"]
            if aside:   # shadow-score what the scanner WOULD have flagged without the stand-aside guard
                summary["setups"].append(f"{sym} stand_aside: {'; '.join(aside[0].reasons)}")
                for st in self.shadow_scanner.scan(snap, extra):
                    if st.direction and st.playbook != "stand_aside" and self._coin_allowed(st.playbook, sym):
                        sd = st.to_dict()
                        self.shadow.record(sd, intraday_plan(sd, self.entry), "stand_aside")
                continue
            for st in setups:
                if st.direction is None or not self._targets(st.playbook):
                    continue
                summary["setups"].append(f"{sym} {st.playbook} {st.direction}")
                self._handle_setup(st.to_dict(), snap, snaps, now, summary)
            if self._targets("id_range"):
                try:
                    self._range_scan(sym, snap, snaps, now, extra, summary)
                except Exception as e:  # noqa: BLE001 - experimental account never breaks the main desk
                    summary["errors"].append(f"range {sym}: {type(e).__name__}")

        # 6) AI learning: score decisions 24h later; label every take/skip call once its outcome is known
        try:
            self._review_decisions({s: sn.candles["15m"] for s, sn in snaps.items()}, now_ms, summary)
        except Exception as e:  # noqa: BLE001 - learning never breaks trading
            summary["errors"].append(f"decision review: {type(e).__name__}")
        try:
            self._learn(snaps, now_ms, summary)
        except Exception as e:  # noqa: BLE001
            summary["errors"].append(f"learning: {type(e).__name__}")
        if self.ai:
            mids = {s.split("/")[0]: p for s, p in self.prices.items()}
            self.ai.memory.evaluate(now_ms, mids, self.ai.eval_days)

        try:   # self-healing: cancel stale/orphaned orders; alert what can't be fixed safely
            from .health import check_desk
            hd = check_desk(self.accounts, now_ms, self.cfg.root)
            summary["actions"] += [f"healed: {h}" for h in hd["healed"]]
            new = [p for p in hd["problems"] if p not in (self._kv("health_problems") or [])]
            if new:
                self.alert.send("Needs attention", "The desk found something it won't fix by itself:\n- " + "\n- ".join(new))
            self._set("health_problems", hd["problems"])
        except Exception as e:  # noqa: BLE001
            summary["errors"].append(f"health: {type(e).__name__}")
        for name, acct in self.accounts.items():
            eq = acct.equity(self.prices)
            self.journal.save_account(acct, self.profiles[name])
            self._set(f"orders:{name}", [o.__dict__ for o in acct.orders])
            self.journal.log_equity(name, eq, acct.balance, len(acct.positions))
            summary["accounts"][name] = {"equity": round(eq, 2), "open": len(acct.positions),
                                         "orders": len(acct.orders), "halted": acct.halted}
        return summary

    # --- feeds --------------------------------------------------------------------------
    def _macro(self, now_ms: int) -> list[dict]:
        try:
            return self.calendar.events(now_ms) if self.calendar else []
        except Exception:  # noqa: BLE001
            return []

    def _events(self) -> list:
        out = list(self.cfg.events())
        for e in getattr(self, "macro", []):
            out.append((e["name"], datetime.fromtimestamp(e["ts"] / 1000, timezone.utc)))
        return out

    def _news(self, now_ms: int, summary: dict) -> list[dict]:
        if not (self.ai and self.news_hub):
            return []
        try:
            return self.news_hub.update(self.ai.desk.screen_headlines, now_ms)
        except Exception as e:  # noqa: BLE001
            summary["errors"].append(f"news: {type(e).__name__}")
            return []

    # --- news severity (every account alike) ----------------------------------------------
    def _news_actions(self, snaps: dict, now_ms: int, summary: dict):
        """0-10 news severity (ai/news.py): >= 4 blocks trades against the news, >= 6 also closes them and
        halves new trade size. Same rule for rules and AI accounts so the comparison stays fair."""
        from .ai.news import news_actions
        coins = [s.split("/")[0] for s in self.symbols]
        self.news_act = news_actions(self.news, now_ms, coins)
        for c, sides in self.news_act["close"].items():
            ev = next((e for e in self.news_act["events"] if c in e["coins"] and e["severity"] >= 6), {})
            for name, acct in self.accounts.items():
                for o in [o for o in acct.orders if o.symbol.split("/")[0] == c and o.side in sides]:
                    acct.orders.remove(o)
                    self.sim.cancelled.append((o, "news"))
                for p in [p for p in acct.positions if p.symbol.split("/")[0] == c and p.side in sides]:
                    sn = snaps.get(p.symbol)
                    if sn is None:
                        continue
                    self._record(self.sim.flatten(acct, p.symbol, sn.bid, sn.ask, now_ms, "news_exit"), summary)
                    self._say(name, f"NEWS EXIT {p.side.upper()} {c}",
                              f"Severity {ev.get('severity')}/10 against the trade: {ev.get('source')}: {ev.get('title')}", summary)
        self._drain(summary)
        if self.news_act["events"]:
            summary["news"] = [f"{e['severity']}/10 {e['against']}s blocked on {','.join(e['coins'])}: {e['title'][:80]}"
                               for e in self.news_act["events"]]

    def _news_block(self, sd: dict) -> dict | None:
        coin = sd["symbol"].split("/")[0]
        if sd.get("direction") not in self.news_act["block"].get(coin, set()):
            return None
        return next((e for e in self.news_act["events"] if coin in e["coins"] and e["against"] == sd["direction"]), {})

    # --- a setup -------------------------------------------------------------------------
    def _plan(self, sd: dict):
        return range_plan(sd) if sd["playbook"] == "id_range" else intraday_plan(sd, self.entry)

    def _handle_setup(self, sd: dict, snap: Snapshot, snaps: dict, now, summary: dict, throttled: str | None = None):
        targets = self._targets(sd["playbook"])
        plan = self._plan(sd)
        if plan is None:
            return
        nb = self._news_block(sd)
        if nb is not None:
            sid = self.shadow.record(sd, plan, "filtered")
            self.shadow.annotate(sid, filter=f"news {nb.get('severity')}/10: {str(nb.get('title'))[:60]}")
            for name in targets:
                self.journal.log_decision(name, sd, "rejected_news", analyst={"news": nb})
            summary["actions"].append(f"NEWS BLOCK {sd['direction']} {sd['symbol'].split('/')[0]}: {nb.get('title')}")
            return
        rule = blocked_by(list(self.p.get("regime_rules") or []) + self.filters.active(), sd)
        sid = self.shadow.record(sd, plan, "filtered" if rule else "candidate")
        if rule:
            self.shadow.annotate(sid, filter=rule.get("title") or str(rule.get("id")))
            for name in targets:
                self.journal.log_decision(name, sd, "filtered", analyst={"rule": rule})
            return
        if throttled:      # logged and shadow-scored, but no AI call (cost cap)
            self.shadow.annotate(sid, filter=throttled)
            for name in targets:
                self.journal.log_decision(name, sd, "throttled", analyst={"reason": throttled})
            return
        brief = None
        try:
            rec = self.shadow.setup_record(sd["playbook"], int(time.time() * 1000) - 30 * 86_400_000)
            acct_ai = next((n for n in sorted(targets) if n in self.ai_accounts and n not in self.ai_from), None)
            brief = self.context.build(sd, plan, snap, snaps, self.accounts.get(acct_ai or "id_plain"), self.prices,
                                       self.journal, acct_ai or "id_plain", self.news, getattr(self, "macro", []), rec)
            bid = store_brief(self.journal.db, brief, sd)
            self.shadow.annotate(sid, brief_id=bid)
        except Exception as e:  # noqa: BLE001 - the brief is context, never a blocker
            summary["errors"].append(f"brief: {type(e).__name__}")
        for name in targets:
            status = self._try(name, sd, snap, now, summary, brief, sid)
            if name not in self.ai_accounts and status:
                self.shadow.annotate(sid, status=status)

    def _try(self, name: str, sd: dict, snap: Snapshot, now, summary: dict, brief: dict | None = None,
             sid: int | None = None) -> str | None:
        acct = self.accounts[name]
        plan = self._plan(sd)
        if plan is None:
            return None
        coin = sd["symbol"].split("/")[0]
        scale = min(sd.get("risk_scale", 1.0), self.news_act.get("size_factor", 1.0))   # severe news: half size
        ai_rec = None
        if name in self.ai_accounts:
            ok, new_stop, size, why = self._ai_gate(name, sd, plan, snap, brief, sid)
            ai_rec = why
            if not ok:
                self.journal.log_decision(name, sd, "rejected_ai", analyst=why)
                self._say(name, f"AI VETO {plan.side.upper()} {coin} ({SETUP_NAMES.get(sd['playbook'], sd['playbook'])})",
                          why.get("reasons", ""), summary)
                return "rejected_ai"
            if new_stop is not None:
                plan.stop = new_stop
            scale = min(scale, size)
        dec = self.risk[name].evaluate(plan, acct, acct.equity(self.prices), snap.bid, snap.ask,
                                       snap.spec.contract_size, snap.spec.maintenance_margin, snap.spec.max_leverage,
                                       now, self._events(), risk_scale=scale)
        if not dec.approved:
            self.journal.log_decision(name, sd, "rejected_risk", analyst=ai_rec, risk=dec.to_dict())
            return "rejected_risk"
        did = self.journal.log_decision(name, sd, "ordered", analyst={"plan": plan.to_dict(), **(ai_rec or {})},
                                        risk=dec.to_dict())
        if sd["playbook"] == "id_range":     # remembered for the range-break exit
            self._set(f"range_pos:{name}:{plan.symbol}", {"level": sd["range"]["level"]["price"], "side": plan.side})
        kw = dict(max_hold_h=plan.max_hold_h, trail_mult=plan.trail_mult, trail_atr=plan.trail_atr,
                  playbook=plan.playbook, tp1=plan.tp1, tp1_frac=plan.tp1_frac)
        try:
            if plan.limit_price:
                self.sim.place_limit(acct, plan.symbol, plan.side, dec.qty, dec.leverage, plan.limit_price, plan.stop,
                                     plan.target, snap.spec.maintenance_margin, snap.ts, plan.limit_expiry_h,
                                     meta={"decision_id": did}, **kw)
                self._say(name, f"ORDER {plan.side.upper()} {coin} ({SETUP_NAMES.get(sd['playbook'], sd['playbook'])})",
                          f"Limit {px(plan.limit_price)}, stop {px(plan.stop)}, first target {px(plan.tp1)}, "
                          f"size {dec.qty:g} {coin} (~{dec.qty * plan.limit_price / max(acct.equity(self.prices), 1):.1f}x "
                          f"of equity), risk {dec.risk_usd:.2f} USD" + (f" (AI size {scale:.2f}x)" if scale < 1 else "")
                          + f". Why: {'; '.join(sd['reasons'])}", summary)
            else:
                pos = self.sim.open(acct, plan.symbol, plan.side, dec.qty, dec.leverage, plan.stop, plan.target,
                                    snap.bid, snap.ask, snap.spec.maintenance_margin, snap.ts, **kw)
                self.sim.filled.append((Order(name, plan.symbol, plan.side, dec.qty, dec.leverage, pos.entry, plan.stop,
                                              None, 0, snap.ts, snap.ts, playbook=plan.playbook,
                                              meta={"decision_id": did}), pos))
                self._drain(summary)
        except ValueError as e:
            self.journal.log_event(name, "order_failed", str(e))
            return "order_failed"
        return "ordered"

    # --- experimental Range (AI) account ---------------------------------------------------
    def _range_scan(self, sym: str, snap: Snapshot, snaps: dict, now, extra: dict, summary: dict):
        """Flag a bounce off a detected support/resistance level for the Range (AI) account. Every candidate is
        logged and shadow-scored; at most intraday.range.max_ai_calls_per_day go to the AI (cost cap)."""
        from .levels import range_candidate
        rc = self.p.get("range") or {}
        c = range_candidate(snap.candles, rc.get("near_atr", 0.3), rc.get("max_away_atr", 1.0), rc.get("min_strength", 2))
        if c is None:
            return
        coin = sym.split("/")[0]
        targets = self._targets("id_range")
        if all(any(x.symbol == sym for x in self.accounts[n].positions + self.accounts[n].orders) for n in targets):
            return                                          # already in (or waiting to get into) a trade on this coin
        key = f"range_seen:{sym}:{c['side']}:{round(c['level']['price'], 6)}"
        bar_ts = int(snap.candles["15m"]["ts"].iloc[-2])
        if bar_ts - (self._kv(key) or 0) < 4 * 3_600_000:   # same level, same side: once per 4h
            return
        self._set(key, bar_ts)
        f, _ = compute_features(snap, extra)
        sd = {"symbol": sym, "playbook": "id_range", "direction": c["side"], "score": 0.5, "reasons": c["reasons"],
              "features": f, "ts": snap.ts, "risk_scale": 1.0,
              "range": {k: c[k] for k in ("level", "opposite", "atr_1h", "atr_15m", "close", "range")}}
        plan = range_plan(sd)
        if plan is None or abs(plan.target - plan.limit_price) < 1.5 * abs(plan.limit_price - plan.stop):
            return                                          # no room to the far level: the risk layer would refuse it
        # cost cap spread over the day: max_ai_calls_per_day = one review per (24 / n)-hour slot, first come first served
        per = max(1, int(rc.get("max_ai_calls_per_day", 4)))
        slot = f"range_slot:{now.strftime('%Y-%m-%d')}:{now.hour * per // 24}"
        throttled = None
        if self._kv(slot):
            throttled = f"AI cost cap: one range review per {24 // per}h (this slot used by {self._kv(slot)})"
        else:
            self._set(slot, coin)
        summary["setups"].append(f"{sym} id_range {c['side']}" + (" (throttled)" if throttled else ""))
        self._handle_setup(sd, snap, snaps, now, summary, throttled)

    def _range_breaks(self, snaps: dict, summary: dict):
        """Range (AI): a 15m close beyond the tested level means the range broke: exit at once."""
        for name in self._targets("id_range"):
            acct = self.accounts[name]
            for p in [p for p in acct.positions if p.playbook == "id_range"]:
                info = self._kv(f"range_pos:{name}:{p.symbol}")
                sn = snaps.get(p.symbol)
                if not info or sn is None or len(sn.candles["15m"]) < 2:
                    continue
                close = float(sn.candles["15m"]["close"].iloc[-2])
                if (close - info["level"]) * p.sign < 0:
                    self._record(self.sim.flatten(acct, p.symbol, sn.bid, sn.ask, sn.ts, "range_broke"), summary)
                    self._say(name, f"RANGE BROKE {p.symbol.split('/')[0]}",
                              f"15m close {close:,.6g} beyond the level {info['level']:,.6g}: closed the {p.side}.", summary)
            self._drain(summary)

    # --- AI ---------------------------------------------------------------------------
    def _ai_gate(self, name: str, sd: dict, plan, snap: Snapshot, brief: dict | None,
                 sid: int | None) -> tuple[bool, float | None, float, dict]:
        """Analyst (charts + brief) -> challenger on approvals. Returns (ok, tighter stop, size factor, record)."""
        from .ai.charts import intraday_set
        key = (sd["symbol"], sd.get("ts"), sd.get("playbook"), sd.get("direction"))
        if name in self.ai_from and key in self._gate_cache:
            return self._gate_cache[key]
        out = self._ai_gate_call(name, sd, plan, snap, brief, sid, intraday_set)
        self._gate_cache[key] = out
        return out

    def _ai_gate_call(self, name, sd, plan, snap, brief, sid, intraday_set):
        coin = sd["symbol"].split("/")[0]
        mem = self.ai.memory
        brief = brief or {"note": "market brief unavailable this run"}
        try:
            closed = {tf: df.iloc[:-1] for tf, df in snap.candles.items()}
            imgs = intraday_set(coin, closed) if self.ai.images else []
            path = None
            if imgs:
                self.ai.charts_dir.mkdir(parents=True, exist_ok=True)
                path = str(self.ai.charts_dir / f"{name}_{coin}_{snap.ts}.png")
                Path(path).write_bytes(imgs[-1])
            a = self.ai.desk.intraday_review(coin, plan.side, sd, {"entry": plan.entry, "stop": plan.stop, "tp1": plan.tp1},
                                             brief, imgs, mem.approved_lessons_text(), mem.accuracy_text(name),
                                             note=RANGE_NOTE.format(target=plan.target) if sd["playbook"] == "id_range" else "")
        except Exception as e:  # noqa: BLE001 - AI trouble never blocks the plain plan
            self.journal.log_event(name, "ai_error", f"{type(e).__name__}: {e}")
            return True, None, 1.0, {}
        price = float(sd["features"]["price"])
        mem.record(name, coin, "analyst", f"entry_{plan.side}", "veto" if a["decision"] == "veto" else "approve",
                   price, a, path)
        self.shadow.annotate(sid, ai_verdict=a["decision"])
        if a["decision"] == "veto":
            return False, None, 1.0, a
        try:
            ch = self.ai.desk.intraday_challenge(coin, plan.side, a, brief)
        except Exception as e:  # noqa: BLE001
            self.journal.log_event(name, "ai_error", f"challenger: {type(e).__name__}")
            ch = {"severity": "none", "objections": []}
        mem.record(name, coin, "challenger", f"entry_{plan.side}", "veto" if ch["severity"] == "serious" else "approve",
                   price, ch, path)
        self.shadow.annotate(sid, challenger=ch["severity"])
        rec = {**a, "challenger": ch}
        if ch["severity"] == "serious":
            rec["reasons"] = "Challenger blocked it: " + "; ".join(ch["objections"])
            return False, None, 1.0, rec
        sign = 1 if plan.side == "long" else -1
        s = a.get("suggested_stop")
        stop = float(s) if a["decision"] == "tighten_stop" and s and (s - plan.stop) * sign > 0 and (plan.entry - s) * sign > 0 else None
        return True, stop, float(a.get("size_factor", 1.0)), rec

    def _manage_events(self, snaps: dict, now_ms: int) -> dict:
        """Why an AI-account position deserves a review right now (live checks, every couple of minutes):
        price near the stop or the first target, a 6+/10 headline on the coin, a funding spike against it, or a
        fast move against it. Returns {(account, position id): reason}."""
        ev = self.p.get("manager_events") or {}
        if not ev.get("enabled", True):
            return {}
        near, fast = ev.get("near_r", 0.25), ev.get("fast_move_r", 0.5)
        spike = ev.get("funding_spike", 0.0001)            # per hour; ~0.01%/h = ~88%/yr
        hot = {}
        for e in (self.news_act or {}).get("events", []):
            if (e.get("severity") or 0) >= 6:
                for c in e.get("coins", []):
                    hot[c] = f"{e['severity']}/10 headline: {e.get('title', '')[:90]}"
        out = {}
        for name in self.ai_accounts:
            for p in self.accounts[name].positions:
                sn = snaps.get(p.symbol)
                if sn is None:
                    continue
                risk = abs(p.entry - (p.initial_stop or p.stop)) or None
                price, coin, why = sn.last, p.symbol.split("/")[0], None
                if risk and abs(price - p.stop) <= near * risk:
                    why = f"price {px(price)} is within {near}R of the stop {px(p.stop)}"
                elif risk and (p.tp1 or p.target) and abs(price - (p.tp1 or p.target)) <= near * risk:
                    why = f"price {px(price)} is within {near}R of the target {px(p.tp1 or p.target)}"
                elif coin in hot:
                    why = hot[coin]
                elif sn.funding_rate is not None and sn.funding_rate * p.sign >= spike:
                    why = f"funding {sn.funding_rate * 100:+.4f}%/h is running against the position"
                elif risk:
                    m15 = sn.candles["15m"]
                    if len(m15) and (float(m15["open"].iloc[-1]) - price) * p.sign >= fast * risk:
                        why = f"fast move against the position: {(float(m15['open'].iloc[-1]) - price) * p.sign / risk:.2f}R this 15m candle"
                if why:
                    out[(name, p.id)] = why
        return out

    def _manage(self, snaps: dict, now_ms: int, summary: dict, events: dict | None = None):
        """Trade Manager: once an hour per open AI-account position, and also when something happens (events from
        _manage_events, at most once per position per 15 minutes). Haiku first, Sonnet if it escalates.
        It can only tighten the stop or exit; it can never widen a stop or add size."""
        events = events or {}
        gap = (self.p.get("manager_events") or {}).get("min_gap_min", 15) * 60_000
        for name in sorted(self.ai_accounts, key=lambda n: (n in self.ai_from, n)):
            acct = self.accounts[name]
            for p in list(acct.positions):
                key = f"managed:{name}:{p.id}"
                last = self._kv(key) or 0
                why = events.get((name, p.id)) if name not in self.ai_from else next(
                    (v for (n, _), v in events.items() if n == self.ai_from[name]), None)
                if now_ms - last < 3_600_000 and not (why and now_ms - last >= gap):
                    continue
                snap = snaps.get(p.symbol)
                if snap is None:
                    continue
                self._set(key, now_ms)
                coin = p.symbol.split("/")[0]
                try:
                    f, _ = compute_features(snap)
                    sd = {"symbol": p.symbol, "playbook": p.playbook, "direction": p.side, "ts": snap.ts,
                          "features": f, "reasons": ["open position review"]}
                    brief = self.context.build(sd, None, snap, snaps, acct, self.prices, self.journal, name,
                                               self.news, getattr(self, "macro", []))
                    pos = {"coin": coin, "side": p.side, "entry": p.entry, "stop": p.stop, "first_target": p.tp1,
                           "why_now": why or "scheduled hourly review",
                           "half_taken": p.tp1 is None, "price": snap.last, "opened_hours_ago": round((now_ms - p.opened_ts) / 3.6e6, 1),
                           "unrealised_r": round((snap.last - p.entry) * p.sign / abs(p.entry - (p.initial_stop or p.stop)), 2)
                           if (p.initial_stop or p.stop) != p.entry else None}
                    mkey = (p.symbol, p.side, p.playbook)
                    if name in self.ai_from and mkey in self._manage_cache:
                        m = self._manage_cache[mkey]   # same call the source account got this hour
                    else:
                        m = self.ai.desk.manage(pos, brief)
                        if m.get("escalate"):
                            m = {**self.ai.desk.manage(pos, brief, senior=True), "escalated": True}
                        self._manage_cache[mkey] = m
                except Exception as e:  # noqa: BLE001
                    self.journal.log_event(name, "ai_error", f"manager: {type(e).__name__}")
                    continue
                self.ai.memory.record(name, coin, "manager", f"manage_{p.side}", m["action"], snap.last, m)
                bid, ask = snap.bid, snap.ask
                ns = m.get("new_stop")
                if m["action"] == "tighten_stop" and ns and (ns - p.stop) * p.sign > 0 and ((bid if p.sign > 0 else ask) - ns) * p.sign > 0:
                    old, p.stop = p.stop, float(ns)
                    self._say(name, f"AI TIGHTEN STOP {coin}", f"{px(old)} -> {px(p.stop)}. Manager: {m['reasons']}", summary)
                elif m["action"] == "exit":
                    fills = self.sim.flatten(acct, p.symbol, bid, ask, now_ms, "ai_exit")
                    self._say(name, f"AI EXIT {coin}", f"Manager closed early: {m['reasons']}", summary)
                    self._record(fills, summary)

    def _ai_review(self, p, f: Fill, summary: dict):
        mem = self.ai.memory
        t = {"coin": p.symbol.split("/")[0], "side": p.side, "setup": p.playbook, "entry": p.entry, "exit": f.exit_price,
             "reason": f.reason, "pnl": round(f.net_pnl, 4), "partial": round(p.partial_pnl, 4),
             "opened": p.opened_ts, "closed": f.ts}
        try:
            decs = [d for d in mem.recent(p.account, 20) if d["coin"] == t["coin"] and d["ts"] >= p.opened_ts - 3_600_000]
            rv = self.ai.desk.review_trade(t, decs)
        except Exception as e:  # noqa: BLE001
            self.journal.log_event(p.account, "ai_error", f"review: {type(e).__name__}")
            return
        mem.add_review(p.account, t["coin"], t, rv)
        if rv.get("lesson"):
            lid = mem.lessons("proposed")[-1]["id"]
            self._say(p.account, f"LESSON PROPOSED #{lid}", f"{rv['lesson']}\nApprove: uv run crypto-desk ai approve {lid} "
                      "--intraday", summary)

    def _learn(self, snaps: dict, now_ms: int, summary: dict):
        """Score news and levels, and once a UTC day write the learning roll-up (data/learning.json)."""
        bars = {s: sn.candles["15m"] for s, sn in snaps.items()}
        try:
            items = json.loads((self.cfg.root / "data" / "news_hub.json").read_text()).get("items", [])
        except (OSError, ValueError):
            items = []
        self.learner.score_news(items, bars, now_ms)
        self.learner.score_levels(bars, now_ms)
        day = time.strftime("%Y-%m-%d", time.gmtime(now_ms / 1000))
        if self._kv("learning_day") == day:
            return
        cc = []
        try:
            from .dashboard.live import close_calls
            from .learning import as_lists
            by_coin = {s.split("/")[0]: sn for s, sn in snaps.items()}
            cc = close_calls(lambda c, tf: as_lists(by_coin[c].candles[tf]), list(by_coin), self.cfg.raw, now_ms,
                             {c for c in by_coin if self._coin_allowed("id_flush", c + "/USDC:USDC")})
        except Exception as e:  # noqa: BLE001
            summary["errors"].append(f"close calls: {type(e).__name__}")
        self.learner.rollup(now_ms, self.ai.memory if self.ai else None, cc)
        self._set("learning_day", day)
        summary.setdefault("learning", []).append("daily roll-up written")

    def _review_decisions(self, bars: dict, now_ms: int, summary: dict):
        n = self.reviewer.label_new(bars, now_ms)
        if self.ai and n:
            self._judge_trials(summary)
        if n:
            summary.setdefault("learning", []).append(f"labelled {n} decisions")
        if not self.ai:
            return
        from .decision_review import STAGES
        mem = self.ai.memory
        for rv in self.reviewer.due_for_ai(now_ms):
            try:
                out = self.ai.desk.review_decision(self.reviewer.case(rv, mem.db))
            except Exception as e:  # noqa: BLE001
                self.journal.log_event("id_ai", "ai_error", f"decision review: {type(e).__name__}")
                return
            coin, what = rv["symbol"].split("/")[0], STAGES.get(rv["stage"], (rv["stage"],))[0]
            lid, trial = None, False
            if out.get("lesson") and out.get("kind") != "bad_luck":
                lid = mem.add_lesson("id_ai", out["lesson"], f"decision review: {coin} {what.lower()}")
                # 9 Dec 2026 (the owner): lessons from repeatable mistakes go live at once as a trial (judged below)
                cfg = self.p.get("decision_review") or {}
                if (out.get("kind") == "repeatable_error" and cfg.get("lesson_trials", True)
                        and len(mem.lessons("trial")) < cfg.get("max_trials", 2)):
                    mem.set_lesson(lid, "trial")
                    trial = True
                    from . import changelog
                    changelog.log(self.cfg.root, "lesson_trial", f"Lesson #{lid} on trial: {out['lesson']}",
                                  {"source": "decision review", "coin": coin}, f"uv run crypto-desk ai reject {lid} --intraday")
            self.reviewer.store_ai(rv["id"], out, lid, now_ms)
            r = rv["r_net"]
            body = (f"{what} on {coin} {rv['direction']} ({rv['playbook']}) was wrong: the trade would have made {r:+.2f}R.\n"
                    f"{out.get('why_wrong', '')}")
            if lid and trial:
                body += (f"\nLesson #{lid} is now live on trial (AI accounts only): {out['lesson']}\n"
                         f"It stays if the analyst's next {cfg.get('trial_calls', 10)} reviewed calls are at least as accurate "
                         f"as before, otherwise it is removed automatically. Remove now: uv run crypto-desk ai reject {lid} --intraday")
            elif lid:
                body += f"\nLesson proposed #{lid}: {out['lesson']}\nApprove: uv run crypto-desk ai approve {lid} --intraday"
            self._say("id_ai", "DECISION REVIEW", body, summary)

    def _judge_trials(self, summary: dict):
        """Keep or remove each lesson on trial once the analyst's next N calls have been reviewed."""
        from . import changelog
        from .decision_review import trial_verdict
        mem = self.ai.memory
        n = (self.p.get("decision_review") or {}).get("trial_calls", 10)
        for l in mem.lessons("trial"):
            v = trial_verdict(self.journal.db, l["approved_ts"] or l["ts"], n)
            if not v or not v["done"]:
                continue
            score = f"analyst right {v['after_pct']}% of its next {n} calls vs {v['before_pct']}% before"
            if v["keep"]:
                mem.set_lesson(l["id"], "approved")
                changelog.log(self.cfg.root, "lesson_kept", f"Lesson #{l['id']} kept after trial: {l['text']}", v,
                              f"uv run crypto-desk ai reject {l['id']} --intraday")
                self._say("id_ai", f"LESSON #{l['id']} KEPT", f"{l['text']}\nTrial passed: {score}.\n"
                          f"Remove: uv run crypto-desk ai reject {l['id']} --intraday", summary)
            else:
                mem.set_lesson(l["id"], "removed")
                changelog.log(self.cfg.root, "lesson_removed", f"Lesson #{l['id']} removed after trial: {l['text']}", v,
                              f"uv run crypto-desk ai approve {l['id']} --intraday")
                self._say("id_ai", f"LESSON #{l['id']} REMOVED", f"{l['text']}\nTrial failed: {score}. Removed automatically.\n"
                          f"Put it back: uv run crypto-desk ai approve {l['id']} --intraday", summary)

    # --- status ---------------------------------------------------------------------
    def status_text(self) -> str:
        lines = []
        for name, acct in self.accounts.items():
            eq = acct.equity(self.prices) if self.prices else acct.balance
            lines.append(f"[{name}] equity {eq:,.2f} USD ({(eq / self.bal - 1) * 100:+.1f}%), "
                         f"{len(acct.positions)} open, {len(acct.orders)} resting orders"
                         + (f", HALTED: {acct.halt_reason}" if acct.halted else ""))
            for p in acct.positions:
                lines.append(f"   {p.side.upper()} {p.qty:g} {p.symbol.split('/')[0]} @ {px(p.entry)} stop {px(p.stop)}"
                             + (f" tp1 {px(p.tp1)}" if p.tp1 else " (half taken, trailing)"))
            n = self.journal.db.execute("SELECT COUNT(*), SUM(net_pnl>0), SUM(net_pnl) FROM trades WHERE account=? "
                                        "AND status='closed'", (name,)).fetchone()
            if n[0]:
                lines.append(f"   closed trades {n[0]}, wins {int(n[1] or 0)}, net {n[2] or 0:+.2f} USD")
        if self.ai:
            sp = self.ai.desk.client.spend_summary()
            lines.append(f"AI ({sp['mode']}): {sp['spent_usd']:.2f} of {sp['cap_usd']:.2f} USD this month. "
                         f"Record: {self.ai.memory.accuracy_text('id_ai')}")
        return "\n".join(lines)


RANGE_NOTE = """RANGE BOUNCE (experimental account, kept apart from the main results). Code saw price test a support/resistance
level (see MARKET BRIEF support_resistance: touches, strength 1-3, busy volume zones, range_now) and close back inside.
Plan: half off at the middle of the range, the rest near the opposite level ({target:.6g}); exit at once on a 15m
close beyond the level. A purely mechanical version of this LOST money in a 2020-2026 backtest (-0.23R a trade: fills at
the edge were often the start of a breakout), so approve only when the chart shows a real rejection at a level that has
held several times, the range is intact (no strong trend pushing through it, no news/positioning driving a breakout),
and the room to the opposite level is worth the risk. Otherwise veto."""


def build_intraday_ai(cfg: Config):
    from .ai.agents import AIDesk
    from .ai.client import AIClient
    from .ai.memory import Memory
    from .daily_desk import AIBundle
    a = cfg.raw.get("ai") or {}
    root = cfg.root / "data"
    root.mkdir(parents=True, exist_ok=True)
    al = Alerter(cfg.raw.get("alerts", {}), prefix="[crypto-desk AI]")
    return AIBundle(desk=AIDesk(AIClient(a, root / "ai_usage.db", notify=al.send), a.get("models") or {}),
                    memory=Memory(root / "ai_memory_intraday.db"), feed=None, charts_dir=root / "charts",
                    eval_days=1, images=a.get("chart_images", True))


def reset_halt(cfg: Config, account: str):
    d = IntradayDesk(cfg, feed=object())
    acct = d.accounts[account]
    acct.halted, acct.halt_reason = False, ""
    acct.peak_equity = acct.balance
    d.journal.save_account(acct, d.profiles[account])
