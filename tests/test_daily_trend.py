import numpy as np
import pandas as pd
import pytest

from crypto_desk.daily_trend import VARIANTS, add_indicators, raw_signal, run_variant, stats


def frame(closes, start="2020-01-01", funding=0.0):
    c = np.asarray(closes, float)
    o = np.r_[c[0], c[:-1]]
    idx = pd.date_range(start, periods=len(c), freq="D", tz="UTC")
    d = pd.DataFrame({"open": o, "high": np.maximum(o, c) * 1.01, "low": np.minimum(o, c) * 0.99, "close": c,
                      "volume": 1.0}, index=idx)
    d["funding_day"] = funding
    return add_indicators(d)


def test_eight_predeclared_variants():
    assert len(VARIANTS) == 8 and len(set(VARIANTS)) == 8


def test_sma_and_donchian_signals():
    r = frame(np.linspace(100, 300, 260)).iloc[-1]
    assert raw_signal("sma200", r, 0, False) == 1
    r = frame(np.linspace(300, 100, 260)).iloc[-1]
    assert raw_signal("sma200", r, 0, False) == 0 and raw_signal("sma200", r, 0, True) == -1
    r = frame(100 * 0.97 ** np.arange(260)).iloc[-1]     # closes break below the prior 20-day low
    assert raw_signal("donchian20", r, 0, True) == -1 and raw_signal("donchian20", r, 0, False) == 0
    assert raw_signal("donchian20", r, -1, True) == -1    # stays short until close > prior 10-day high


def test_uptrend_long_beats_flat_and_pays_costs():
    up = frame(100 * 1.003 ** np.arange(500))
    fr = {"BTC": up, "ETH": up}
    r = run_variant("sma200|long_flat", fr, up.index[250], up.index[-1])
    assert r["equity"].iloc[-1] > 200 and r["fees"] > 0 and len(r["trades"]) >= 1


def test_downtrend_long_flat_stays_in_cash_and_short_profits():
    dn = frame(100 * 0.997 ** np.arange(500))
    fr = {"BTC": dn, "ETH": dn}
    flat = run_variant("sma200|long_flat", fr, dn.index[250], dn.index[-1])
    assert flat["equity"].iloc[-1] == pytest.approx(200)
    short = run_variant("sma200|long_flat_short", fr, dn.index[250], dn.index[-1])
    assert short["equity"].iloc[-1] > 200


def test_long_funding_is_charged():
    up = frame(100 * 1.003 ** np.arange(500), funding=0.0003)
    fr = {"BTC": up, "ETH": up}
    assert run_variant("sma200|long_flat", fr, up.index[250], up.index[-1])["funding"] > 0


def test_stop_then_no_instant_reentry():
    # rise, sharp drop that hits the 3-ATR stop while still above the SMA, then flat
    c = list(100 * 1.004 ** np.arange(400)) + [100 * 1.004 ** 399 * 0.9] * 60   # 10% drop, still above SMA100
    f = frame(c)
    r = run_variant("sma100|long_flat", {"BTC": f, "ETH": f}, f.index[250], f.index[-1])
    btc = [t for t in r["trades"] if t["coin"] == "BTC"]
    # stopped out once, and no re-entry because the signal never switched off and on again
    assert [t["reason"] for t in btc] == ["stop"]


def test_min_order_value_skips_tiny_entries():
    up = frame(100 * 1.003 ** np.arange(500))
    r = run_variant("sma200|long_flat", {"BTC": up, "ETH": up}, up.index[250], up.index[-1], balance=10)
    assert r["skipped_small"] > 0 and not r["trades"]


def test_stats():
    eq = pd.Series([100, 120, 90, 150.0], index=pd.date_range("2020-01-01", periods=4, freq="365D", tz="UTC"))
    s = stats(eq, 6)
    assert s["max_drawdown_pct"] == -25.0 and s["total_return_pct"] == 50.0 and s["trades_per_year"] == 2.0


def test_fast_variants():
    up = frame(100 * 1.003 ** np.arange(300)).iloc[-1]
    assert raw_signal("sma50", up, 0, False) == 1
    c = list(100 * 0.997 ** np.arange(280)) + list(100 * 0.997 ** 279 * 1.01 ** np.arange(1, 21))
    r = frame(c).iloc[-1]       # sharp rebound: above the 50-day but still below the 200-day
    assert raw_signal("sma50", r, 0, False) == 1
    assert raw_signal("donchian20f", r, 0, False) == 0


def test_x10_40_and_blend():
    from crypto_desk.daily_trend import run_blend
    up = frame(100 * 1.003 ** np.arange(500))
    assert raw_signal("x10_40", up.iloc[-1], 0, False) == 1
    fr = {"BTC": up, "ETH": up}
    b = run_blend(fr, up.index[250], up.index[-1])
    assert b["equity"].iloc[0] == pytest.approx(200, rel=0.01) and b["equity"].iloc[-1] > 200
    assert len(b["trades"]) >= 3
