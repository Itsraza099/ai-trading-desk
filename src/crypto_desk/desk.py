"""The desk loop: feed -> simulator housekeeping -> risk state -> scanner -> agents -> risk -> executor -> journal."""
from __future__ import annotations

import logging
import time
from datetime import datetime, timezone

from .agents import build_agents
from .config import Config
from .executor import execute
from .feed import CrossVenue, MarketFeed, Snapshot
from .journal import Journal
from .planner import rule_plan
from .risk import RiskManager
from .scanner import Scanner
from .simulator import Fill, PaperExchange

log = logging.getLogger(__name__)
COOLDOWN_MS = 15 * 60_000


class TradingDesk:
    def __init__(self, cfg: Config, feed: MarketFeed | None = None, journal: Journal | None = None):
        self.cfg = cfg
        self.feed = feed or MarketFeed(cfg.symbols, cfg.timeframes, cfg.raw.get("candle_limit", 300),
                                       cfg.exchange)
        self.journal = journal or Journal(cfg.path("db"))
        venues = cfg.raw.get("cross_venues") or []
        self.xvenue = CrossVenue(venues, cfg.symbols) if venues and feed is None else None
        s = cfg.sim
        self.sim = PaperExchange(s["maker_fee"], s["taker_fee"], s["slippage_bps"], s["funding_hours_utc"])
        self.funding_period_h = s.get("funding_period_h", 8)
        self.scanner = Scanner(cfg.scanner)
        self.plan_opts = cfg.raw.get("planner") or {}
        self.agents = build_agents(cfg.agents, cfg.scanner, self.plan_opts)
        self.accounts, self.risk, self.profiles, self.no_ai = {}, {}, {}, set()
        for name, a in cfg.accounts.items():
            prof = cfg.risk_profile(a["risk_profile"])
            if a.get("agents") is False:
                self.no_ai.add(name)
            self.profiles[name] = prof.name
            self.accounts[name] = self.journal.load_account(name, s["starting_balance"])
            self.risk[name] = RiskManager(prof, s["taker_fee"], s["slippage_bps"], s["maker_fee"],
                                          s.get("min_notional", 0))
        self.last_candle_ts: dict[str, int] = {}
        self.cooldown: dict[tuple, int] = {}
        self.last_aside: dict[str, str] = {}
        self.prices: dict[str, float] = {}

    # ------------------------------------------------------------------------
    def _record_fills(self, fills: list[Fill]):
        for f in fills:
            self.journal.close_trade(f)
            trade = {**f.position.to_dict(), "exit_reason": f.reason, "exit_price": f.exit_price,
                     "net_pnl": f.net_pnl}
            self.journal.set_review(f.position.trade_id, self.agents.reviewer.review(trade))
            log.info("[%s] closed %s %s %s @ %.2f net %.2f", f.position.account, f.position.side,
                     f.position.symbol, f.reason, f.exit_price, f.net_pnl)
            if f.reason == "liquidation":
                self.journal.log_event(f.position.account, "liquidation", f"{f.position.symbol} trade {f.position.trade_id}")

    def _drain_orders(self):
        for od, pos in self.sim.filled:
            self.journal.open_trade(pos, od.playbook, od.meta.get("decision_id"))
            log.info("[%s] limit filled %s %s @ %.2f", pos.account, pos.side, pos.symbol, pos.entry)
        for od, why in self.sim.cancelled:
            self.journal.log_event(od.account, "order_cancelled", f"{od.symbol} {od.side} @ {od.price}: {why}")
        self.sim.filled.clear()
        self.sim.cancelled.clear()

    def _housekeeping(self, snap: Snapshot, now: datetime):
        one = snap.candles["1m"]
        closed = one.iloc[:-1]
        sym = snap.symbol
        prev = self.last_candle_ts.get(sym)
        new = closed if prev is None else closed[closed["ts"] > prev]
        if prev is None:
            new = new.tail(0)   # first cycle: don't replay history
        if len(closed):
            self.last_candle_ts[sym] = int(closed["ts"].iloc[-1])
        for acct in self.accounts.values():
            for _, c in new.iterrows():
                self._record_fills(self.sim.on_candle(acct, sym, c.open, c.high, c.low, c.close, int(c.ts)))
            # live tick between candles
            self._record_fills(self.sim.on_candle(acct, sym, snap.last, snap.last, snap.last, snap.last, snap.ts))
            self._drain_orders()
            paid = self.sim.apply_funding(acct, sym, snap.funding_rate, snap.last, now)
            if paid:
                self.journal.log_event(acct.name, "funding", f"{sym} {'paid' if paid > 0 else 'received'} {abs(paid):.4f}")

    # ------------------------------------------------------------------------
    def cycle(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(timezone.utc)
        events = self.cfg.events()
        summary = {"time": now.isoformat(timespec="seconds"), "setups": [], "opened": [], "rejected": [],
                   "errors": [], "accounts": {}}
        snaps: dict[str, Snapshot] = {}
        for sym in self.cfg.symbols:
            try:
                snaps[sym] = self.feed.snapshot(sym)
                self.prices[sym] = snaps[sym].last
            except Exception as e:  # noqa: BLE001
                log.exception("feed failed for %s", sym)
                summary["errors"].append(f"{sym}: {e}")
        for snap in snaps.values():
            self._housekeeping(snap, now)

        # news scout: may veto or flatten, never open
        news = {sym: self.agents.news.assess(sym) for sym in snaps}
        for sym, n in news.items():
            if n["flatten"]:
                for acct in self.accounts.values():
                    self.sim.cancel_orders(acct, sym, "news_flatten")
                    self._record_fills(self.sim.flatten(acct, sym, snaps[sym].bid, snaps[sym].ask, snaps[sym].ts, "news_flatten"))

        # risk state + kill switch
        for name, acct in self.accounts.items():
            eq = acct.equity(self.prices)
            for ev in self.risk[name].update_state(acct, eq, now):
                log.warning("[%s] %s", name, acct.halt_reason)
                self.journal.log_event(name, ev, acct.halt_reason)
                self.sim.cancel_orders(acct, None, "kill_switch")
                for snap in snaps.values():
                    self._record_fills(self.sim.flatten(acct, snap.symbol, snap.bid, snap.ask, snap.ts, "kill_switch"))

        # scan -> agents -> risk -> executor
        blackout = self.risk[next(iter(self.risk))].blackout(now, events)
        for sym, snap in snaps.items():
            extra = {"oi_change_1h": self.feed.oi_change(sym)}
            if snap.funding_rate is not None:
                extra["funding_8h"] = snap.funding_rate * 8 / self.funding_period_h
            if self.xvenue:
                try:
                    extra.update(self.xvenue.extras(sym))
                except Exception as e:  # noqa: BLE001
                    summary["errors"].append(f"cross-venue {sym}: {e}")
            setups = self.scanner.scan(snap, extra, blackout, news[sym]["hot"])
            for st in setups:
                sd = st.to_dict()
                summary["setups"].append(f"{sym} {st.playbook} {st.direction or ''} {st.score}")
                if st.playbook == "stand_aside":
                    why = "; ".join(st.reasons)
                    if self.last_aside.get(sym) != why:
                        self.journal.log_decision("all", sd, "stand_aside")
                        self.last_aside[sym] = why
                    continue
                self.last_aside.pop(sym, None)
                key = (sym, st.playbook, st.direction)
                if snap.ts - self.cooldown.get(key, 0) < COOLDOWN_MS:
                    continue
                self.cooldown[key] = snap.ts
                self._process_setup(sd, snap, news[sym], now, events, summary)

        for name, acct in self.accounts.items():
            eq = acct.equity(self.prices)
            self.journal.save_account(acct, self.profiles[name])
            self.journal.log_equity(name, eq, acct.balance, len(acct.positions))
            summary["accounts"][name] = {"equity": round(eq, 2), "balance": round(acct.balance, 2),
                                         "open": len(acct.positions), "halted": acct.halted}
        return summary

    def _process_setup(self, sd: dict, snap: Snapshot, news: dict, now, events, summary):
        a = self.agents
        if news["veto"]:
            self.journal.log_decision("all", sd, "rejected_news", news=news)
            return
        # No-AI baseline accounts: rule plan straight to the risk layer.
        rplan = rule_plan(sd, self.plan_opts)
        for name in self.no_ai:
            if rplan:
                self._try_open(name, sd, rplan, snap, now, events, summary, {"plan": rplan.to_dict(), "source": "rules"},
                               None, None, news)
        agent_accts = [n for n in self.accounts if n not in self.no_ai]
        if not agent_accts:
            return
        ana = a.analyst.analyze(sd)
        if ana["action"] != "trade":
            self.journal.log_decision("agents", sd, "skipped", analyst=ana)
            return
        plan = ana["plan"]
        ana_rec = {**ana, "plan": plan.to_dict()}
        ch = a.challenger.challenge(sd, plan)
        if ch["verdict"] != "approve":
            self.journal.log_decision("agents", sd, "rejected_challenger", analyst=ana_rec, challenger=ch)
            summary["rejected"].append(f"{snap.symbol} {sd['playbook']}: challenger {ch['objections']}")
            return
        age = (snap.ts - int(snap.candles["1m"]["ts"].iloc[-1])) / 1000
        ck = a.checker.check(sd, plan, snap.spread_bps, age)
        if not ck["ok"]:
            self.journal.log_decision("agents", sd, "rejected_checker", analyst=ana_rec, challenger=ch, checker=ck)
            summary["rejected"].append(f"{snap.symbol} {sd['playbook']}: checker {ck['issues']}")
            return
        for name in agent_accts:
            self._try_open(name, sd, plan, snap, now, events, summary, ana_rec, ch, ck, news)

    def _try_open(self, name, sd, plan, snap, now, events, summary, ana_rec, ch, ck, news):
        acct = self.accounts[name]
        eq = acct.equity(self.prices)
        dec = self.risk[name].evaluate(plan, acct, eq, snap.bid, snap.ask, snap.spec.contract_size,
                                       snap.spec.maintenance_margin, snap.spec.max_leverage, now, events,
                                       risk_scale=sd.get("risk_scale", 1.0))
        if not dec.approved:
            self.journal.log_decision(name, sd, "rejected_risk", ana_rec, ch, ck, dec.to_dict(), news)
            summary["rejected"].append(f"[{name}] {snap.symbol} {sd['playbook']}: risk {dec.reasons}")
            return
        did = self.journal.log_decision(name, sd, "opened", ana_rec, ch, ck, dec.to_dict(), news)
        try:
            pos = execute(self.sim, self.journal, acct, plan, dec, snap.bid, snap.ask,
                          snap.spec.maintenance_margin, snap.ts, did)
            if hasattr(pos, "entry"):
                summary["opened"].append(f"[{name}] {pos.side} {pos.qty} {pos.symbol} @ {pos.entry:.2f} "
                                         f"stop {pos.stop} tgt {pos.target} lev {pos.leverage}x liq {pos.liq:.2f}")
            else:
                summary["opened"].append(f"[{name}] limit {pos.side} {pos.qty} {pos.symbol} @ {pos.price:.2f} "
                                         f"stop {pos.stop} (expires in {plan.limit_expiry_h}h)")
        except ValueError as e:
            self.journal.db.execute("UPDATE decisions SET outcome='rejected_executor' WHERE id=?", (did,))
            self.journal.db.commit()
            summary["rejected"].append(f"[{name}] executor: {e}")

    def run(self, minutes: int | None = None):
        n = 0
        while minutes is None or n < minutes:
            t0 = time.time()
            s = self.cycle()
            log.info("cycle %s setups=%s opened=%s accounts=%s", s["time"], s["setups"], s["opened"], s["accounts"])
            n += 1
            if minutes is not None and n >= minutes:
                break
            time.sleep(max(0, self.cfg.raw.get("loop_seconds", 60) - (time.time() - t0)))
