"""Level reader + experimental Range (AI) account (9 Dec 2026)."""
import numpy as np
import pandas as pd

from crypto_desk.levels import range_candidate, read
from crypto_desk.planner import range_plan

T_END = 1_796_800_000_000 // 3_600_000 * 3_600_000
TF = {"15m": 900_000, "1h": 3_600_000, "4h": 14_400_000}


def frame(tf: str, n: int, last: dict | None = None) -> pd.DataFrame:
    """A clean sideways market: price swings 100 <-> 110 once a day. Last row = the forming bar."""
    step = TF[tf]
    ts = T_END - step * np.arange(n)[::-1]
    mid = 105 + 5 * np.sin(2 * np.pi * ts / 86_400_000)
    o = np.r_[mid[0], mid[:-1]]
    df = pd.DataFrame({"ts": ts, "open": o, "high": np.maximum(o, mid) + 0.3, "low": np.minimum(o, mid) - 0.3,
                       "close": mid, "volume": 1000.0})
    if last:
        for k, v in last.items():
            df.loc[df.index[-2], k] = v
    df.index = pd.to_datetime(df.ts, unit="ms", utc=True)
    return df


def candles(last15=None):
    return {"15m": frame("15m", 1000, last15), "1h": frame("1h", 400), "4h": frame("4h", 300)}


def test_levels_find_the_range_edges():
    lv = read(candles(), 105.0)
    assert lv["support"] and lv["resistance"]
    s = max(lv["support"], key=lambda x: x["strength"])
    r = max(lv["resistance"], key=lambda x: x["strength"])
    assert abs(s["price"] - 99.7) < 0.8 and s["strength"] == 3 and s["touches"] >= 5
    assert abs(r["price"] - 110.3) < 0.8 and r["strength"] == 3


def test_bounce_off_support_is_a_long_candidate_and_plans_inside_the_range():
    c = range_candidate(candles({"open": 101.0, "low": 99.8, "high": 101.2, "close": 101.0}))
    assert c and c["side"] == "long" and c["opposite"]["price"] > 109
    sd = {"symbol": "X/USDC:USDC", "direction": "long", "reasons": c["reasons"], "range": c}
    p = range_plan(sd)
    assert p.stop < c["level"]["price"] < p.limit_price < p.tp1 < p.target < c["opposite"]["price"]
    assert p.tp1_frac == 0.5 and p.max_hold_h == 24 and p.trail_mult is None


def test_no_candidate_mid_range():
    assert range_candidate(candles({"open": 105.0, "low": 104.5, "high": 105.5, "close": 105.0})) is None


def test_prices_keep_digits_for_cheap_coins():
    from crypto_desk.pricefmt import px, sig
    assert px(48160.5) == "48,160.50" and px(0.048643) == "0.048643" and px(60.427) == "60.427"
    assert sig(0.0486431234) == 0.0486431
