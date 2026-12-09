"""Executor: plain code. Sends approved, risk-sized orders to the PAPER simulator only."""
from __future__ import annotations

from .journal import Journal
from .risk import RiskDecision, TradePlan
from .simulator import Account, Order, PaperExchange, Position


def execute(sim: PaperExchange, journal: Journal, acct: Account, plan: TradePlan, decision: RiskDecision,
            bid: float, ask: float, mmr: float, ts: int, decision_id: int | None) -> Position | Order:
    """Market plans open now and are journaled now. Limit plans rest as orders; the desk journals
    them when (if) they fill."""
    if not decision.approved:
        raise ValueError("executor refuses unapproved decisions")
    kw = dict(max_hold_h=plan.max_hold_h, trail_mult=plan.trail_mult, trail_atr=plan.trail_atr, playbook=plan.playbook)
    if plan.limit_price:
        return sim.place_limit(acct, plan.symbol, plan.side, decision.qty, decision.leverage, plan.limit_price,
                               plan.stop, plan.target, mmr, ts, plan.limit_expiry_h,
                               meta={"decision_id": decision_id}, **kw)
    pos = sim.open(acct, plan.symbol, plan.side, decision.qty, decision.leverage, plan.stop, plan.target,
                   bid=bid, ask=ask, mmr=mmr, ts=ts, **kw)
    journal.open_trade(pos, plan.playbook, decision_id)
    return pos
