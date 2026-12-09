"""Rule-based trade planner: turns a setup into entry/stop/exit with no AI.

Used by the stub analyst, by the no-AI baseline account and by the backtester.

Options (config `planner:`):
  exit:  fixed  -> stop + fixed reward:risk target
         trail  -> ATR trailing stop, no target (let winners run)
  trail_mult:   ATRs for the initial stop AND the trail (trail mode)
  entry: market -> taker fill now
         limit  -> maker limit `limit_offset_atr` ATRs better than the signal price, cancelled after
                   `limit_expiry_h` hours if price never trades through it
"""
from __future__ import annotations

from .risk import TradePlan

# playbook: (atr timeframe, stop in ATRs, target in R, max hold hours)
RULES = {
    "trend_follow":   ("15m", 1.5, 2.0, 24),
    "trend_htf":      ("1h", 2.0, 3.0, 24 * 7),
    "mean_reversion": ("1h", 1.0, 2.0, 12),
    "news_reaction":  ("15m", 1.5, 2.0, 6),
    "squeeze_watch":  ("1h", 1.5, 2.0, 24),
    "vol_breakout":   ("1h", 1.5, 3.0, 72),
    "flush_fade":     ("15m", 0.5, 2.0, 12),   # stop beyond the flush extreme + 0.5 ATR
}
TREND_PLAYBOOKS = {"trend_follow", "trend_htf", "vol_breakout"}

# Intraday swing exits (pre-registered 7 Dec 2026), the same for every intraday setup:
#   stop at structure (below/above the setup's swing point), take 50% at 1.5R and move the stop to breakeven,
#   trail the rest at 2 x 1h ATR, close anything still open after 24h.
#   Entry: maker limit 0.1 x 15m ATR better than the signal price, cancelled after 1h if not filled.
INTRADAY_EXIT = {"tp1_r": 1.5, "tp1_frac": 0.5, "trail_atr_1h": 2.0, "max_hold_h": 24,
                 "limit_offset_atr15": 0.1, "limit_expiry_h": 1}
MAX_HOLD_H = {"id_donchian4h": 72}      # the 4h breakout was tested with up to 3 days' hold


def intraday_plan(setup: dict, entry: str = "limit") -> TradePlan | None:
    d, pb, f = setup["direction"], setup["playbook"], setup["features"]
    if d is None:
        return None
    x = INTRADAY_EXIT
    sign = 1 if d == "long" else -1
    m15, h1 = f["15m"], f["1h"]
    price = f["price"]
    px = price - sign * x["limit_offset_atr15"] * m15["atr"] if entry == "limit" else price
    if pb == "id_pullback":
        stop = (m15["low3"] - 0.25 * m15["atr"]) if d == "long" else (m15["high3"] + 0.25 * m15["atr"])
    elif pb == "id_asia_break":
        stop = (m15["asia_hi"] + m15["asia_lo"]) / 2          # back to mid-range = the breakout failed
    elif pb == "id_failed_break":
        stop = (h1["low"] - 0.25 * h1["atr"]) if d == "long" else (h1["high"] + 0.25 * h1["atr"])
    elif pb == "id_flush":
        stop = (m15["low"] - 0.5 * m15["atr"]) if d == "long" else (m15["high"] + 0.5 * m15["atr"])
    elif pb == "id_donchian4h":
        h4 = f["4h"]
        stop = h4["close"] - sign * 2 * h4["atr"]             # 2 x 4h ATR from the breakout close
    else:
        return None
    dist = (px - stop) * sign
    if dist <= 0:
        return None
    plan = TradePlan(symbol=setup["symbol"], side=d, stop=round(stop, 6), target=None, entry=px, playbook=pb,
                     thesis="; ".join(setup["reasons"]), confidence=setup["score"], source="rules",
                     max_hold_h=MAX_HOLD_H.get(pb, x["max_hold_h"]), trail_mult=x["trail_atr_1h"], trail_atr=h1["atr"],
                     limit_price=round(px, 6) if entry == "limit" else None,
                     limit_expiry_h=x["limit_expiry_h"] if entry == "limit" else 0.0)
    plan.tp1 = round(px + sign * x["tp1_r"] * dist, 6)
    plan.tp1_frac = x["tp1_frac"]
    return plan
def range_plan(setup: dict) -> TradePlan | None:
    """Experimental Range (AI) account: limit entry just inside the tested level, stop 0.5 x 1h ATR beyond it,
    half off at the middle of the range (stop -> breakeven), the rest at the opposite level minus 0.25 ATR, 24h max.
    A 15m close beyond the level exits at once (intraday_desk)."""
    r, d = setup.get("range") or {}, setup["direction"]
    if not r or d not in ("long", "short"):
        return None
    sign = 1 if d == "long" else -1
    lvl, opp, atr = r["level"]["price"], r["opposite"]["price"], r["atr_1h"]
    px = r["close"] - sign * 0.1 * r["atr_15m"]
    stop = lvl - sign * 0.5 * atr
    target = opp - sign * 0.25 * atr
    mid = (lvl + opp) / 2
    if (px - stop) * sign <= 0 or (mid - px) * sign <= 0 or (target - mid) * sign <= 0:
        return None
    plan = TradePlan(symbol=setup["symbol"], side=d, stop=round(stop, 6), target=round(target, 6), entry=px, playbook="id_range",
                     thesis="; ".join(setup["reasons"]), confidence=setup.get("score", 0.5), source="rules", max_hold_h=24,
                     trail_mult=None, trail_atr=0.0, limit_price=round(px, 6), limit_expiry_h=1.0)
    plan.tp1, plan.tp1_frac = round(mid, 6), 0.5
    return plan


DEFAULTS = {"exit": "fixed", "trail_mult": 3.0, "trail_max_hold_h": 24 * 30, "entry": "market",
            "limit_offset_atr": 0.25, "limit_expiry_h": 3}


def rule_plan(setup: dict, opts: dict | None = None) -> TradePlan | None:
    o = {**DEFAULTS, **(opts or {})}
    d, pb, f = setup["direction"], setup["playbook"], setup["features"]
    if d is None or pb not in RULES:
        return None
    tf, k, rr, hold = RULES[pb]
    price = f["price"]
    atr = f[tf]["atr"]
    sign = 1 if d == "long" else -1
    trail = o["exit"] == "trail" and pb in TREND_PLAYBOOKS
    limit = o["entry"] == "limit"
    entry = price - sign * o["limit_offset_atr"] * atr if limit else price
    if trail:
        k, hold = o["trail_mult"], o["trail_max_hold_h"]
    if pb == "flush_fade":
        extreme = f["15m"]["low"] if d == "long" else f["15m"]["high"]
        stop = extreme - sign * k * atr
    else:
        stop = entry - sign * k * atr
    dist = abs(entry - stop)
    target = None if trail else entry + sign * rr * dist
    return TradePlan(symbol=setup["symbol"], side=d, stop=round(stop, 6), target=None if target is None else round(target, 6),
                     entry=entry, playbook=pb, thesis="; ".join(setup["reasons"]), confidence=setup["score"],
                     source="rules", max_hold_h=hold, trail_mult=k if trail else None, trail_atr=atr if trail else 0.0,
                     limit_price=round(entry, 6) if limit else None, limit_expiry_h=o["limit_expiry_h"] if limit else 0.0)
