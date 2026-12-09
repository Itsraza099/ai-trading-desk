"""Weekly strategist: reviews the week, proposes rules, and the rule lab tests each one on 2020-2026 history
before the owner sees it. Nothing switches on without his approval (crypto-desk filters approve N).

Run: uv run crypto-desk strategist run   (also started automatically on Monday mornings by the daily job)
"""
from __future__ import annotations

import json
import logging
import time
from pathlib import Path

from .alerts import Alerter
from .config import Config
from .filters import FilterStore, validate
from .journal import Journal

log = logging.getLogger(__name__)
WEEK = 7 * 86_400_000


def digest(cfg: Config, now_ms: int | None = None) -> dict:
    now_ms = now_ms or int(time.time() * 1000)
    since = now_ms - WEEK
    j = Journal(cfg.root / cfg.raw["intraday"].get("db", "data/intraday.db"))
    db = j.db
    trades = [dict(r) for r in db.execute(
        "SELECT account, symbol, side, playbook, entry, exit_price, net_pnl, exit_reason, opened_ts, closed_ts "
        "FROM trades WHERE status='closed' AND closed_ts >= ?", (since,))]
    try:
        shadow = [dict(zip([c[0] for c in db.execute("SELECT * FROM shadow LIMIT 0").description], r))
                  for r in db.execute("SELECT * FROM shadow WHERE ts >= ? AND eval_ts IS NOT NULL", (since,))]
    except Exception:  # noqa: BLE001
        shadow = []
    briefs = {}
    try:
        for r in db.execute("SELECT id, brief FROM briefs WHERE ts >= ?", (since,)):
            b = json.loads(r[1])
            briefs[r[0]] = {"session": b.get("session"), "filter_features": b.get("filter_features"),
                            "volatility": (b.get("volatility") or {}).get("label")}
    except Exception:  # noqa: BLE001
        pass
    for s in shadow:
        s["context"] = briefs.get(s.get("brief_id"))
        s.pop("reasons", None)
    try:
        from .decision_review import DecisionReviewer
        calls = DecisionReviewer(db).summary(since)
    except Exception:  # noqa: BLE001
        calls = {}
    return {"week_ending_utc": time.strftime("%Y-%m-%d", time.gmtime(now_ms / 1000)), "closed_trades": len(trades),
            "trades": trades, "shadow_setups": shadow, "decision_accuracy": calls,
            "learning": {k: v for k, v in __import__("crypto_desk.learning", fromlist=["load"]).load(cfg.root).items()
                         if k in ("ai_by_regime_30d", "ai_accuracy", "news_calibration_30d", "levels_30d", "close_calls_7d")},
            "active_filters": FilterStore(cfg.root / "data" / "filters.json").active()}


def passes_gate(ev: dict, g: dict) -> tuple[bool, str]:
    """Stricter than 'helps': the rule must improve out-of-sample profit factor AND return, not hurt in-sample,
    keep enough trades to mean something, and not strip out most of the setups."""
    o, i = ev.get("out_of_sample") or {}, ev.get("in_sample")
    if not i or not o:
        return False, "failed: backtest incomplete"
    pf = lambda x: x["profit_factor"] or 0  # noqa: E731
    checks = [(ev["verdict"] == "helps", "out-of-sample profit factor and return both improve"),
              (pf(i["with_rule"]) >= pf(i["baseline"]), "in-sample profit factor not worse"),
              ((o["with_rule"]["trades"] or 0) >= g.get("min_trades", 30), f"at least {g.get('min_trades', 30)} out-of-sample trades left"),
              (o["trades_removed_pct"] <= g.get("max_removed_pct", 50), f"removes at most {g.get('max_removed_pct', 50)}% of trades")]
    failed = [why for ok, why in checks if not ok]
    return (not failed), ("passed: " + "; ".join(w for _, w in checks)) if not failed else ("failed: " + "; ".join(failed))


def run(cfg: Config, desk=None, lab=None, alerter: Alerter | None = None, now_ms: int | None = None) -> dict:
    from .daily_desk import build_ai
    from .rule_lab import RuleLab
    d = digest(cfg, now_ms)
    desk = desk or build_ai(cfg).desk
    out = desk.strategize(d)
    store = FilterStore(cfg.root / "data" / "filters.json")
    alert = alerter or Alerter(cfg.raw.get("alerts", {}), prefix="[crypto-desk STRATEGIST]")
    lab = lab or RuleLab(cfg)
    results = []
    for p in out.get("proposals", [])[:3]:
        rule = {"title": p["title"], "rationale": p["rationale"], "setups": p.get("setups") or [],
                "side": p.get("side", "both"), "conditions": p.get("conditions", [])}
        errs = validate(rule)
        if errs:
            results.append({**rule, "rejected": errs})
            continue
        rule["evidence"] = lab.evaluate([rule])
        rule["proposed_at"] = int(time.time() * 1000)
        rid = store.propose(rule)
        results.append(rule)
        ev = rule["evidence"]
        o = ev["out_of_sample"]
        # the owner, 9 Dec 2026 ("Auto-apply, tell me, easy undo"): rules that pass the backtest gate go live on their own
        # for all accounts (rules and AI alike, so the comparison stays fair); risk limits never change by themselves.
        gate = (cfg.raw.get("learning") or {}).get("auto_apply_rules") or {}
        ok, why = passes_gate(ev, gate)
        rule["gate"] = why
        if gate.get("enabled") and ok and store.approve(rid):
            from . import changelog
            rule["status"] = "active"
            undo = f"uv run crypto-desk filters remove {rid}"
            changelog.log(cfg.root, "rule_auto_applied", f"Skip-rule #{rid}: {rule['title']}",
                          {"conditions": rule["conditions"], "side": rule["side"], "evidence": o, "gate": why}, undo)
            alert.send(f"AUTO-APPLIED skip-rule #{rid}: {rule['title']}",
                       f"{rule['rationale']}\nBacktest out-of-sample: profit factor {o['baseline']['profit_factor']} -> "
                       f"{o['with_rule']['profit_factor']}, return {o['baseline']['return_pct']}% -> {o['with_rule']['return_pct']}%, "
                       f"removes {o['trades_removed_pct']}% of trades. Gate {why}.\nApplies to all accounts. Undo: {undo}")
            continue
        alert.send(f"Rule proposal #{rid}: {rule['title']}",
                   f"{rule['rationale']}\nBacktest out-of-sample ({ev['periods']['out_of_sample']}): profit factor "
                   f"{o['baseline']['profit_factor']} -> {o['with_rule']['profit_factor']}, return "
                   f"{o['baseline']['return_pct']}% -> {o['with_rule']['return_pct']}%, removes "
                   f"{o['trades_removed_pct']}% of trades. Verdict: {ev['verdict'].replace('_', ' ')}.\n"
                   f"Approve: uv run crypto-desk filters approve {rid}   Reject: uv run crypto-desk filters reject {rid}")
    report = {"summary": out.get("summary"), "proposals": results, "closed_trades": d["closed_trades"],
              "shadow_scored": len(d["shadow_setups"])}
    path = cfg.root / "data" / "strategist"
    path.mkdir(parents=True, exist_ok=True)
    (path / f"{d['week_ending_utc']}.json").write_text(json.dumps(report, indent=1, default=str))
    if not results:
        alert.send("Weekly strategist", f"{out.get('summary')}\nNo rule proposals this week.")
    return report
