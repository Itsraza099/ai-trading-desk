"""Rule lab: tests "skip when ..." filter rules on history before anyone switches them on.

The intraday setups are scanned once (2020-07 -> now, BTC+ETH by default) and cached; every rule is then
simulated on the cached setups for an in-sample period (rules are chosen here) and an out-of-sample period
(rules are judged here), with the same simulator, fees and exits as the live desk.

Used by:
  - the regime filter (a small pre-declared family of rules; ship only if it helps out-of-sample)
  - the weekly strategist (each AI-proposed rule is tested here before the owner sees it)
"""
from __future__ import annotations

import logging
import pickle
import time
from datetime import datetime, timezone
from pathlib import Path

from .backtest import DECIDE_MS, load_symbol, scan_history, simulate
from .config import Config
from .feed import TF_MS
from .filters import blocked_by
from .planner import intraday_plan
from .scanner import Scanner

log = logging.getLogger(__name__)
SETUPS = ["id_flush", "id_failed_break"]
IS_END = "2024-01-01"


def _ms(d: str) -> int:
    return int(datetime.fromisoformat(d).replace(tzinfo=timezone.utc).timestamp() * 1000)


class RuleLab:
    def __init__(self, cfg: Config, symbols: list[str] | None = None, start: str = "2020-07-01",
                 is_end: str = IS_END, cache_dir: Path | None = None):
        self.cfg = cfg
        self.symbols = symbols or ["BTC/USDC:USDC", "ETH/USDC:USDC"]
        self.start, self.split = _ms(start), _ms(is_end)
        self.end = (int(time.time() * 1000) // DECIDE_MS) * DECIDE_MS
        self.cache = (cache_dir or cfg.root / "data" / "backtests") / f"rulelab_{'_'.join(s.split('/')[0] for s in self.symbols)}.pkl"
        self.datas = None
        self.setups = None

    def load(self):
        self.datas = {s: load_symbol(self.cfg, s, self.start, self.end) for s in self.symbols}
        if self.cache.exists() and time.time() - self.cache.stat().st_mtime < 7 * 86400:
            self.setups = pickle.loads(self.cache.read_bytes())
        else:
            sc = Scanner({**self.cfg.scanner, "playbooks": SETUPS})
            self.setups = [s for d in self.datas.values()
                           for s in scan_history(d, sc, self.start, self.end, 0.5e-4, TF_MS["15m"])]
            self.cache.parent.mkdir(parents=True, exist_ok=True)
            self.cache.write_bytes(pickle.dumps(self.setups))
        return self

    def run(self, rules: list[dict], lo: int, hi: int) -> dict:
        sel = [s for s in self.setups if lo <= s.ts < hi and not (rules and blocked_by(rules, s.to_dict()))]
        r = simulate("lab", self.cfg, self.datas, sel, "intraday_standard", lo, hi, 0.5e-4, {},
                     decide_ms=TF_MS["15m"], plan_fn=lambda sd: intraday_plan(sd, "limit"))
        m = r.metrics()
        return {k: m.get(k) for k in ("trades", "win_rate", "avg_R", "profit_factor", "return_pct", "max_drawdown_pct")}

    def evaluate(self, rules: list[dict]) -> dict:
        """Baseline vs with-rules, in-sample and out-of-sample."""
        if self.setups is None:
            self.load()
        out = {}
        for name, (lo, hi) in {"in_sample": (self.start, self.split), "out_of_sample": (self.split, self.end)}.items():
            base, withr = self.run([], lo, hi), self.run(rules, lo, hi)
            out[name] = {"baseline": base, "with_rule": withr,
                         "trades_removed_pct": round(100 * (1 - (withr["trades"] or 0) / max(base["trades"] or 1, 1)), 1)}
        o = out["out_of_sample"]
        pf_b, pf_r = o["baseline"]["profit_factor"] or 0, o["with_rule"]["profit_factor"] or 0
        out["verdict"] = ("helps" if (pf_r > pf_b and (o["with_rule"]["return_pct"] or -1e9) > (o["baseline"]["return_pct"] or -1e9))
                          else "does_not_help")
        out["periods"] = {"in_sample": f"{datetime.fromtimestamp(self.start / 1000, timezone.utc):%Y-%m-%d} to {IS_END}",
                          "out_of_sample": f"{IS_END} to {datetime.fromtimestamp(self.end / 1000, timezone.utc):%Y-%m-%d}"}
        return out


# Pre-declared regime-filter candidates (written before any results were seen, 7 Dec 2026).
REGIME_CANDIDATES = {
    "extreme volatility (>2x normal)": [{"conditions": [{"field": "vol_regime", "op": ">", "value": 2.0}]}],
    "high volatility (>1.5x normal)": [{"conditions": [{"field": "vol_regime", "op": ">", "value": 1.5}]}],
    "dead market (<0.7x normal)": [{"conditions": [{"field": "vol_regime", "op": "<", "value": 0.7}]}],
    "flat 4h trend (<0.3 ATR)": [{"conditions": [{"field": "trend_strength", "op": "<", "value": 0.3}]}],
    "weak 4h trend (<0.5 ATR)": [{"conditions": [{"field": "trend_strength", "op": "<", "value": 0.5}]}],
    "Asia session": [{"conditions": [{"field": "session", "op": "in", "value": ["asia"]}]}],
    "late US session": [{"conditions": [{"field": "session", "op": "in", "value": ["late"]}]}],
    "stretched 1h RSI": [{"side": "long", "conditions": [{"field": "rsi_1h", "op": ">", "value": 70}]},
                         {"side": "short", "conditions": [{"field": "rsi_1h", "op": "<", "value": 30}]}],
    "crowded funding": [{"side": "long", "conditions": [{"field": "funding_8h", "op": ">", "value": 0.0002}]},
                        {"side": "short", "conditions": [{"field": "funding_8h", "op": "<", "value": -0.0002}]}],
    "low-volume signal bar (<1x)": [{"conditions": [{"field": "vol_ratio_15m", "op": "<", "value": 1.0}]}],
}


def regime_study(cfg: Config, symbols: list[str] | None = None) -> dict:
    """Choose the best candidate IN-SAMPLE (must keep >= 40% of trades), then judge it OUT-OF-SAMPLE.
    Every candidate's out-of-sample result is reported too, for transparency."""
    lab = RuleLab(cfg, symbols).load()
    res = {}
    for name, rules in REGIME_CANDIDATES.items():
        res[name] = lab.evaluate(rules)
        log.info("%s: %s", name, res[name]["verdict"])

    def is_gain(r):
        i = r["in_sample"]
        if i["trades_removed_pct"] > 60:
            return -1e9
        return (i["with_rule"]["return_pct"] or -1e9) - (i["baseline"]["return_pct"] or 0)
    best = max(res, key=lambda k: is_gain(res[k]))
    return {"candidates": res, "chosen_in_sample": best, "chosen_out_of_sample": res[best]["out_of_sample"],
            "ship": res[best]["verdict"] == "helps" and is_gain(res[best]) > 0}
