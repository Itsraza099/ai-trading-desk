"""Deterministic stand-ins for the Claude agents. Same inputs/outputs as the live versions."""
from __future__ import annotations

from ..planner import rule_plan
from ..risk import TradePlan


class StubAnalyst:
    """Market Analyst stand-in: the rule planner (ATR stop, fixed R target, time exit)."""
    name = "analyst"

    def __init__(self, plan_opts: dict | None = None):
        self.opts = plan_opts or {}

    def analyze(self, setup: dict, chart_png: bytes | None = None) -> dict:
        plan = rule_plan(setup, self.opts)
        if plan is None:
            return {"action": "pass", "plan": None, "notes": "no direction"}
        plan.source = "stub"
        return {"action": "trade", "plan": plan, "notes": "stub analyst: rule planner"}


class StubChallenger:
    """Risk Challenger stand-in: objects to weak setups."""
    name = "challenger"

    def challenge(self, setup: dict, plan: TradePlan) -> dict:
        objections = []
        if setup["score"] < 0.6:
            objections.append(f"setup score {setup['score']} below 0.6")
        return {"verdict": "reject" if objections else "approve", "objections": objections, "source": "stub"}


class StubChecker:
    """Pre-Trade Checker: the code checks are real; the Haiku sanity check is stubbed."""
    name = "checker"

    def __init__(self, scanner_cfg: dict):
        self.max_spread = scanner_cfg["max_spread_bps"]

    def check(self, setup: dict, plan: TradePlan, spread_bps: float, data_age_s: float) -> dict:
        issues = []
        price = setup["features"]["price"]
        stop_pct = abs(price - plan.stop) / price
        if data_age_s > 180:
            issues.append(f"market data {data_age_s:.0f}s old")
        if spread_bps > self.max_spread:
            issues.append(f"spread {spread_bps:.1f}bps")
        if not 0.002 <= stop_pct <= 0.05:
            issues.append(f"stop distance {stop_pct:.2%} outside 0.2%-5%")
        if plan.target is None and not plan.trail_mult:
            issues.append("no target and no trailing stop")
        return {"ok": not issues, "issues": issues, "llm_sanity": "skipped (stub)"}


class StubNewsScout:
    """News Scout stand-in: never vetoes. Live version scores free feeds and can veto/flatten, never open."""
    name = "news"

    def assess(self, symbol: str) -> dict:
        return {"veto": False, "flatten": False, "hot": False, "items": [], "source": "stub"}


class StubReviewer:
    """Post-Trade Reviewer stand-in: classifies by exit reason; proposes no rule changes."""
    name = "reviewer"

    def review(self, trade: dict) -> dict:
        cause = {"target": "thesis played out", "stop": "stopped out (thesis wrong or noise)",
                 "liquidation": "risk failure: liquidated", "flatten": "flattened by desk"}.get(
            trade.get("exit_reason"), "other")
        return {"cause": cause, "proposals": [], "source": "stub"}
