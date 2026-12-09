import numpy as np
import pandas as pd

from crypto_desk.indicators import atr, ema, enrich, macd, rsi, support_resistance, volume_ratio, vwap
from crypto_desk.feed import ohlcv_frame
from conftest import make_candles


def test_ema_matches_definition():
    s = pd.Series([1.0, 2, 3, 4, 5])
    e = ema(s, 3)  # alpha 0.5
    assert e.iloc[-1] == 4.0625


def test_rsi_bounds_and_extremes():
    up = pd.Series(np.arange(1, 50, dtype=float))
    assert rsi(up).iloc[-1] == 100
    down = pd.Series(np.arange(50, 1, -1, dtype=float))
    assert rsi(down).iloc[-1] < 1
    flat = pd.Series([5.0] * 30)
    assert rsi(flat).iloc[-1] == 50
    zig = pd.Series([1.0, 2] * 30)
    assert 40 < rsi(zig).iloc[-1] < 60


def test_macd_sign_follows_trend():
    up = pd.Series(np.linspace(100, 200, 100))
    m = macd(up)
    assert m["macd"].iloc[-1] > 0 and set(m.columns) == {"macd", "signal", "hist"}


def test_atr_constant_range():
    df = pd.DataFrame({"high": [11.0] * 50, "low": [9.0] * 50, "close": [10.0] * 50})
    assert abs(atr(df).iloc[-1] - 2.0) < 1e-9


def test_vwap_resets_daily_and_volume_ratio():
    df = ohlcv_frame(make_candles([100.0] * 30 + [110.0] * 30, "1h"))
    v = vwap(df)
    assert v.notna().all()
    df.loc[df.index[-1], "volume"] = 500
    assert volume_ratio(df).iloc[-1] == 5.0


def test_support_resistance_finds_levels():
    closes = [100, 105, 110, 105, 100, 95, 90, 95, 100, 105, 110, 105, 100, 95, 90, 95, 100, 102] * 3
    df = ohlcv_frame(make_candles([float(c) for c in closes], "1h", wick=0))
    lv = support_resistance(df, window=3, tolerance=0.01)
    assert any(abs(x - 110) < 2 for x in lv["resistance"])
    assert any(abs(x - 90) < 2 for x in lv["support"])


def test_enrich_columns():
    df = ohlcv_frame(make_candles([float(x) for x in range(100, 400)], "15m"))
    out = enrich(df)
    for c in ("ema20", "ema50", "ema200", "rsi", "macd", "hist", "atr", "vwap", "vol_ratio"):
        assert c in out
