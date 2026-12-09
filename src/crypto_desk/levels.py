"""Support / resistance levels and "is it ranging?" from code (free, no AI).

Used by the market brief the AI agents read, by the experimental Range (AI) account to flag candidates, and by the
dashboard chart. Swing pivots on 1h and 4h, merged into zones and scored by touches, plus the busiest price zones of
the last 7 days (volume profile).
"""
from __future__ import annotations

import numpy as np
import pandas as pd

from .indicators import enrich


def closed_frames(candles: dict, n_forming: int = 1) -> dict:
    """Snapshot candles (closed + forming) -> closed, enriched 15m / 1h / 4h frames."""
    out = {}
    for tf in ("15m", "1h", "4h"):
        df = candles.get(tf)
        if df is None or len(df) <= n_forming + 60:
            out[tf] = pd.DataFrame()
            continue
        out[tf] = enrich(df.iloc[:-n_forming] if n_forming else df)
    return out


def read(candles: dict, price: float, n: int = 4) -> dict:
    f = closed_frames(candles)
    return levels(f["1h"], f["4h"], f["15m"], price, n)


def levels(h1: pd.DataFrame, h4: pd.DataFrame, m15: pd.DataFrame, price: float, n: int = 4) -> dict:
    """Support / resistance from code: swing pivots on 1h (last 10 days) and 4h (last 40 days), merged when
    closer than 0.4 x 1h ATR, scored by how many times price turned there, plus the busiest price zones of the
    last 7 days (volume profile). The nearest n each side of the price."""
    if h1.empty or "atr" not in h1:
        return {"support": [], "resistance": [], "range": None}
    atr = float(h1.atr.iloc[-1])
    pts = []
    for df, bars, w, src in ((h1.iloc[-240:], 3, 1.0, "1h"), (h4.iloc[-240:] if not h4.empty else h4, 2, 1.5, "4h")):
        if df.empty:
            continue
        hi, lo, ts = df.high.to_numpy(), df.low.to_numpy(), df.ts.to_numpy()
        for i in range(bars, len(df) - bars):
            if hi[i] == hi[i - bars:i + bars + 1].max():
                pts.append((float(hi[i]), w, int(ts[i]), src))
            if lo[i] == lo[i - bars:i + bars + 1].min():
                pts.append((float(lo[i]), w, int(ts[i]), src))
    pts.sort()
    clusters: list[list] = []
    for p in pts:
        if clusters and p[0] - clusters[-1][-1][0] <= 0.4 * atr:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    lv = []
    for c in clusters:
        wsum = sum(x[1] for x in c)
        lv.append({"price": sum(x[0] * x[1] for x in c) / wsum, "touches": len(c), "score": wsum,
                   "last": max(x[2] for x in c), "sources": sorted({x[3] for x in c}), "volume_node": False})
    if not m15.empty:
        v = m15.iloc[-672:]
        tp = ((v.high + v.low + v.close) / 3).to_numpy()
        lo_, hi_ = float(v.low.min()), float(v.high.max())
        if hi_ > lo_:
            bins = np.linspace(lo_, hi_, 61)
            vol, _ = np.histogram(tp, bins=bins, weights=v.volume.to_numpy())
            mids = (bins[:-1] + bins[1:]) / 2
            peaks = [i for i in range(1, 59) if vol[i] >= vol[i - 1] and vol[i] >= vol[i + 1]]
            for i in sorted(peaks, key=lambda i: -vol[i])[:3]:
                near = [x for x in lv if abs(x["price"] - mids[i]) <= 0.4 * atr]
                if near:
                    near[0]["volume_node"] = True
                    near[0]["score"] += 1.5
                else:
                    lv.append({"price": float(mids[i]), "touches": 0, "score": 1.5, "last": int(v.ts.iloc[-1]),
                               "sources": ["volume"], "volume_node": True})
    for x in lv:
        x["strength"] = 3 if x["score"] >= 4 else 2 if x["score"] >= 2 else 1
        x["dist_atr"] = round((x["price"] - price) / atr, 2)
    sup = sorted([x for x in lv if x["price"] < price and x["score"] >= 1.5], key=lambda x: -x["price"])[:n]
    res = sorted([x for x in lv if x["price"] >= price and x["score"] >= 1.5], key=lambda x: x["price"])[:n]
    return {"support": sup, "resistance": res, "range": range_now(h1), "atr_1h": atr}


def range_now(h1: pd.DataFrame) -> dict | None:
    """Is BTC ranging right now? Same test as the range study (docs/backtests/range-2026-12-09), 24h and 48h.
    Shown for information: the study found trading these ranges lost money, so the bot does not."""
    from .range_lab import MIN_TOUCH, TOUCH_TOL, W_MAX, W_MIN, _touches, adx
    if len(h1) < 60:
        return None
    ax = float(adx(h1)[-1])
    best = None
    for look in (24, 48):
        s = h1.iloc[-look:]
        a = float(h1.atr.iloc[-1])
        top, bot = float(s.high.max()), float(s.low.min())
        tt = _touches(s.high.to_numpy() >= top - TOUCH_TOL * a)
        tb = _touches(s.low.to_numpy() <= bot + TOUCH_TOL * a)
        w = (top - bot) / a
        ok = W_MIN <= w <= W_MAX and tt >= MIN_TOUCH and tb >= MIN_TOUCH and ax < 25
        why = [] if ok else ([f"width {w:.1f}× hourly ATR (needs 3–10)"] if not W_MIN <= w <= W_MAX else []) + \
            ([f"top touched {tt}× (needs 2)"] if tt < MIN_TOUCH else []) + ([f"bottom touched {tb}× (needs 2)"] if tb < MIN_TOUCH else []) + \
            ([f"trend strength ADX {ax:.0f} (needs < 25)"] if ax >= 25 else [])
        r = {"hours": look, "top": top, "bottom": bot, "touches_top": tt, "touches_bottom": tb, "width_atr": round(w, 1),
             "adx": round(ax, 1), "valid": ok, "why_not": why, "since": int(s.ts.iloc[0])}
        if ok or best is None:
            best = r
        if ok:
            break
    return best


def range_candidate(candles: dict, near_atr: float = 0.3, max_away_atr: float = 1.0, min_strength: int = 3) -> dict | None:
    """Experimental Range (AI) account: did the last closed 15m bar test a support (resistance) of strength >= 2
    and close back above (below) it? Looser than the mechanical rule that failed the backtest
    (docs/backtests/range-2026-12-09): the AI analyst decides whether the bounce is real.
    Returns the candidate with its level, the opposite level (target) and why, or None."""
    f = closed_frames(candles)
    m15, h1 = f["15m"], f["1h"]
    if m15.empty or h1.empty:
        return None
    bar = m15.iloc[-1]
    close = float(bar.close)
    lv = levels(h1, f["4h"], m15, close, n=6)
    atr = lv.get("atr_1h") or 0
    if not atr:
        return None
    out = []
    for s in lv["support"]:          # nearest first
        if s["strength"] >= min_strength and bar.low <= s["price"] + near_atr * atr and close > s["price"] \
                and close - s["price"] <= max_away_atr * atr and bar.close_pos >= 0.5:      # closed in the top half: rejection
            opp = next((r for r in lv["resistance"] if r["price"] > close + 0.5 * atr), None)
            out.append(("long", s, opp))
            break
    for r in lv["resistance"]:
        if r["strength"] >= min_strength and bar.high >= r["price"] - near_atr * atr and close < r["price"] \
                and r["price"] - close <= max_away_atr * atr and bar.close_pos <= 0.5:
            opp = next((s for s in lv["support"] if s["price"] < close - 0.5 * atr), None)
            out.append(("short", r, opp))
            break
    if len(out) != 1 or out[0][2] is None:     # both edges at once (too tight) or nothing to aim at
        return None
    side, level, opp = out[0]
    word = "support" if side == "long" else "resistance"
    reasons = [f"15m bar tested {word} {level['price']:,.6g} ({level['touches']} touches, strength {level['strength']}/3"
               + (", busy volume zone" if level["volume_node"] else "") + f") and closed back {'above' if side == 'long' else 'below'} it",
               f"opposite level {opp['price']:,.6g} ({'resistance' if side == 'long' else 'support'}, "
               f"{abs(opp['price'] - close) / atr:.1f} hourly ATR away)"]
    rn = lv.get("range")
    if rn:
        reasons.append(f"range check: {'valid range' if rn['valid'] else 'not a confirmed range (' + '; '.join(rn['why_not']) + ')'}")
    return {"side": side, "level": level, "opposite": opp, "atr_1h": atr, "atr_15m": float(bar.atr), "close": close,
            "bar_ts": int(bar.ts), "range": rn, "reasons": reasons, "levels": lv}
