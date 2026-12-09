"""Trade filters: small, explicit "skip this setup when ..." rules.

The same features are computed live and in the backtester (from the scanner's feature dict), so every rule
can be tested on 2020-2026 history before it is switched on. Used by the regime filter and by the weekly
strategist's proposals. Active filters live in data/filters.json; only the owner approves additions.
"""
from __future__ import annotations

import json
import math
from pathlib import Path

FIELDS = {
    "session": "asia (00-07 UTC) | london (07-12) | overlap (12-16) | newyork (16-21) | late (21-24)",
    "utc_hour": "hour of the signal bar, 0-23 UTC",
    "vol_regime": "1h ATR% divided by its own recent median (1 = normal, 2 = twice as volatile)",
    "trend_strength": "4h |EMA20 - EMA50| in 4h ATRs (0 = flat, >1 = strong trend)",
    "funding_8h": "funding rate on an 8h basis (0.0001 = 0.01%)",
    "vol_ratio_15m": "volume of the signal 15m bar vs its 20-bar average",
    "rsi_1h": "1h RSI(14)",
    "vwap_dist_atr": "(price - session VWAP) in 15m ATRs, signed",
}
OPS = ("<", ">", "<=", ">=", "in", "not_in")


def session_of(hour: float) -> str:
    h = int(hour)
    return "asia" if h < 7 else "london" if h < 12 else "overlap" if h < 16 else "newyork" if h < 21 else "late"


def features_of(f: dict) -> dict:
    m15, h1, h4 = f.get("15m", {}), f.get("1h", {}), f.get("4h", {})
    out = {}
    hour = m15.get("utc_hour")
    if hour is not None:
        out["utc_hour"], out["session"] = hour, session_of(hour)
    if h1.get("atr_pct") and h1.get("atr_pct_med"):
        out["vol_regime"] = h1["atr_pct"] / h1["atr_pct_med"]
    if h4.get("atr"):
        out["trend_strength"] = abs(h4["ema20"] - h4["ema50"]) / h4["atr"]
    fund = f.get("funding_8h", f.get("funding_rate"))
    if fund is not None:
        out["funding_8h"] = fund
    if "vol_ratio" in m15:
        out["vol_ratio_15m"] = m15["vol_ratio"]
    if "rsi" in h1:
        out["rsi_1h"] = h1["rsi"]
    if m15.get("atr") and "vwap" in m15:
        out["vwap_dist_atr"] = (m15["close"] - m15["vwap"]) / m15["atr"]
    return out


def _cond(v, op: str, target) -> bool:
    if v is None or (isinstance(v, float) and math.isnan(v)):
        return False
    if op == "in":
        return v in target
    if op == "not_in":
        return v not in target
    return {"<": v < target, ">": v > target, "<=": v <= target, ">=": v >= target}[op]


def matches(rule: dict, setup: dict) -> bool:
    """A rule matches (= the setup is skipped) when it applies to this setup/side and ALL its conditions hold."""
    if rule.get("setups") and setup["playbook"] not in rule["setups"]:
        return False
    if rule.get("side", "both") not in ("both", setup.get("direction")):
        return False
    feats = features_of(setup["features"])
    return all(_cond(feats.get(c["field"]), c["op"], c["value"]) for c in rule.get("conditions", []))


def blocked_by(rules: list[dict], setup: dict) -> dict | None:
    for r in rules:
        if matches(r, setup):
            return r
    return None


def validate(rule: dict) -> list[str]:
    errs = []
    for c in rule.get("conditions", []):
        if c.get("field") not in FIELDS:
            errs.append(f"unknown field {c.get('field')}")
        if c.get("op") not in OPS:
            errs.append(f"unknown op {c.get('op')}")
    if not rule.get("conditions"):
        errs.append("no conditions")
    return errs


class FilterStore:
    """data/filters.json: {"active": [rule...], "proposed": [rule + evidence ...]}"""

    def __init__(self, path: Path):
        self.path = path

    def load(self) -> dict:
        if self.path.exists():
            try:
                return json.loads(self.path.read_text())
            except json.JSONDecodeError:
                pass
        return {"active": [], "proposed": []}

    def save(self, d: dict):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(d, indent=1, default=str))

    def active(self) -> list[dict]:
        return self.load().get("active", [])

    def propose(self, rule: dict) -> int:
        d = self.load()
        rule["id"] = 1 + max([r.get("id", 0) for r in d["active"] + d["proposed"]] or [0])
        rule["status"] = "proposed"
        d["proposed"].append(rule)
        self.save(d)
        return rule["id"]

    def approve(self, rule_id: int) -> bool:
        d = self.load()
        for r in list(d["proposed"]):
            if r.get("id") == rule_id:
                d["proposed"].remove(r)
                r["status"] = "active"
                d["active"].append(r)
                self.save(d)
                return True
        return False

    def reject(self, rule_id: int) -> bool:
        d = self.load()
        for r in d["proposed"]:
            if r.get("id") == rule_id:
                r["status"] = "rejected"
                self.save(d)
                return True
        return False

    def remove_active(self, rule_id: int) -> bool:
        d = self.load()
        n = len(d["active"])
        d["active"] = [r for r in d["active"] if r.get("id") != rule_id]
        self.save(d)
        return len(d["active"]) < n
