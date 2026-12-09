import numpy as np
import pandas as pd
import pytest

from crypto_desk import setup_lab as L

T0 = L.ms("2024-01-01")


def coin(bars):
    """bars: list of (open, high, low, close) on 15m; 1h ATR fixed at 10 (trail = 20)."""
    bars = [(100, 100, 100, 100)] + list(bars)          # the signal bar, closing at T0
    n = len(bars)
    m = pd.DataFrame(bars, columns=["open", "high", "low", "close"])
    m["ts"] = T0 - L.M15 + np.arange(n) * L.M15
    m["cts"] = m.ts + L.M15
    m["atr"] = 10.0
    h = pd.DataFrame({"ts": [T0 - L.H1], "cts": [T0], "atr": [10.0]})
    return L.Coin("BTC", {"15m": m, "1h": h}, np.array([T0]), np.array([0.0]),
                  np.zeros(n // 4 + 10), T0 // L.H1)


def sig(side=1, stop=90.0, ref=100.0, hold=24):
    return pd.DataFrame({"t": [T0], "side": [side], "stop": [stop], "ref": [ref], "hold": [hold]})


def test_stop_checked_before_target_in_same_bar():
    c = coin([(100, 120, 85, 110)] + [(110, 111, 109, 110)] * 10)
    tr = L.run_trades(c, sig(), "market", False, T0, T0 + 10**10, 0.0, 0.0)
    assert tr[0]["why"] == "stop" and tr[0]["gross"] < 0


def test_take_profit_then_breakeven():
    # entry 100, stop 90 -> 1R = 10, tp1 = 115; then price falls back to entry -> breakeven on the rest
    c = coin([(100, 101, 99, 100), (100, 116, 100, 114), (114, 114, 99, 99)] + [(99, 99, 98, 98)] * 4)
    tr = L.run_trades(c, sig(), "market", False, T0, T0 + 10**10, 0.0, 0.0)
    t = tr[0]
    slip = L.SLIP
    px = 100 * (1 + slip)
    tp1 = px + 1.5 * (px - 90)                  # 1.5R from the slipped fill
    expect = 0.5 * (tp1 - px) / px + 0.5 * (px * (1 - slip) - px) / px
    assert t["why"] == "stop" and t["gross"] == pytest.approx(expect, rel=1e-6)


def test_limit_must_trade_through_and_expires():
    # limit at 100 - 0.1*10 = 99; lows never go below 99 -> no trade
    c = coin([(100, 101, 99.5, 100)] * 8)
    assert L.run_trades(c, sig(), "limit", False, T0, T0 + 10**10, 0.0, 0.0) == []


def test_time_exit_and_fees():
    c = coin([(100, 100.5, 99.5, 100)] * 12)
    tr = L.run_trades(c, sig(hold=1), "market", False, T0, T0 + 10**10, 0.0001, 0.0005)
    assert tr[0]["why"] == "time" and tr[0]["fees"] == pytest.approx(0.001)


def test_leverage_cap_shrinks_r():
    tr = pd.DataFrame({"sf": [0.001, 0.01], "net": [0.01, 0.01]})
    r = L.r_of(tr)
    assert r.iloc[0] == pytest.approx(5.0)        # capped at 5x notional: 5 * 1% / 1%
    assert r.iloc[1] == pytest.approx(1.0)        # 1x notional: exactly 1R
