import numpy as np
import pandas as pd
import pytest

from crypto_desk.backtest import BAR_MS, DECIDE_MS, SymbolData, simulate, scan_history, TFS
from crypto_desk.feed import TF_MS
from crypto_desk.indicators import FEATURE_COLS, enrich
from crypto_desk.planner import rule_plan
from crypto_desk.scanner import Scanner, Setup
from crypto_desk.config import load_config

from crypto_desk.scanner import PLAYBOOKS

# exercise every playbook, including the ones switched off in config
P = {**load_config().scanner, "playbooks": list(PLAYBOOKS[:-1])}


def base_f(**over):
    tf = {"open": 100, "high": 101, "low": 99, "close": 100, "ema20": 100, "ema50": 100, "ema200": 100, "rsi": 50,
          "macd": 0, "hist": 0, "atr": 1.0, "vwap": 100, "vol_ratio": 1, "atr_pct": 0.01, "atr_pct_med": 0.01,
          "atr_rank100": 0.5, "touch_lo3": 0, "touch_hi3": 0, "hh20": 105, "ll20": 95, "compressed": 0,
          "body_atr": 0, "range_atr": 1, "close_pos": 0.5}
    f = {"price": 100, "bid": 99.99, "ask": 100.01, "spread_bps": 2, "funding_rate": 0.0001}
    for k in ("5m", "15m", "1h", "4h"):
        f[k] = dict(tf)
    for path, v in over.items():
        tfk, key = path.split("__") if "__" in path else (None, path)
        if tfk:
            f[tfk][key] = v
        else:
            f[key] = v
    return f


def names(f, p=P):
    return {s.playbook: s for s in Scanner(p).scan_features(f, "BTC/USDT:USDT", 0)}


def test_vol_breakout_after_compression():
    f = base_f(**{"1h__compressed": 1, "1h__close": 106, "1h__vol_ratio": 2})
    assert names(f)["vol_breakout"].direction == "long"


def test_flush_fade_long_after_flush_down():
    f = base_f(**{"15m__range_atr": 4, "15m__vol_ratio": 5, "15m__body_atr": -2, "15m__close_pos": 0.6,
                  "15m__low": 95})
    s = names(f)["flush_fade"]
    assert s.direction == "long"
    plan = rule_plan(s.to_dict())
    assert plan.stop == pytest.approx(95 - 0.5)  # beyond the flush low


def test_trend_htf_long():
    f = base_f(**{"4h__ema20": 105, "4h__ema50": 100, "4h__close": 108, "1h__touch_lo3": 1, "1h__close": 101,
                  "1h__ema20": 100, "1h__rsi": 55})
    assert names(f)["trend_htf"].direction == "long"


def test_crowding_filter_blocks_chasing_longs():
    over = {"1h__compressed": 1, "1h__close": 106, "1h__vol_ratio": 2}
    assert "vol_breakout" in names(base_f(**over))
    assert "vol_breakout" not in names(base_f(xfunding=0.001, **over))


def test_vol_scaled_mode_shrinks_then_blocks():
    p = {**P, "vol_mode": "scaled"}
    f = base_f(**{"1h__atr_pct": 0.02, "1h__atr_pct_med": 0.01, "1h__compressed": 1, "1h__close": 106,
                  "1h__vol_ratio": 2})
    s = names(f, p)["vol_breakout"]
    assert s.risk_scale == pytest.approx(0.5)
    f = base_f(**{"1h__atr_pct": 0.04, "1h__atr_pct_med": 0.01})
    assert list(names(f, p)) == ["stand_aside"]
    # fixed mode: 4% > 3% blocks too, 2% doesn't
    assert list(names(base_f(**{"1h__atr_pct": 0.04}))) == ["stand_aside"]


def test_risk_scale_shrinks_size():
    from crypto_desk.risk import RiskManager, TradePlan
    from crypto_desk.simulator import Account
    from datetime import datetime, timezone
    rm = RiskManager(load_config().risk_profile("standard"), slippage_bps=0)
    a = Account("t", 1000, peak_equity=1000, day_start_equity=1000, week_start_equity=1000)
    now = datetime(2026, 12, 7, tzinfo=timezone.utc)
    full = rm.evaluate(TradePlan("X", "long", 98, 104), a, 1000, 100, 100, 0.001, 0.004, 125, now)
    half = rm.evaluate(TradePlan("X", "long", 98, 104), a, 1000, 100, 100, 0.001, 0.004, 125, now, risk_scale=0.5)
    over = rm.evaluate(TradePlan("X", "long", 98, 104), a, 1000, 100, 100, 0.001, 0.004, 125, now, risk_scale=5)
    assert half.qty == pytest.approx(full.qty / 2, abs=0.002) and over.qty == full.qty


def synthetic_data(symbol, closes_15m, start_ms):
    n = len(closes_15m)
    ts = start_ms + np.arange(n) * BAR_MS
    c = np.asarray(closes_15m, float)
    o = np.r_[c[0], c[:-1]]
    df = pd.DataFrame({"ts": ts, "open": o, "high": np.maximum(o, c) * 1.001, "low": np.minimum(o, c) * 0.999,
                       "close": c, "volume": 100.0 + 50 * np.abs(np.sin(np.arange(n)))},
                      index=pd.to_datetime(ts, unit="ms", utc=True))
    frames, arrays, closes = {}, {}, {}
    for tf in TFS:
        rule = {"15m": "15min", "1h": "1h", "4h": "4h", "1d": "1D"}[tf]
        r = df.resample(rule).agg({"ts": "first", "open": "first", "high": "max", "low": "min", "close": "last",
                                   "volume": "sum"}).dropna()
        e = enrich(r)
        frames[tf], arrays[tf] = e, e.reindex(columns=list(FEATURE_COLS)).to_numpy(float)
        closes[tf] = e["ts"].to_numpy("int64") + TF_MS[tf]
    return SymbolData(symbol, frames, arrays, closes, frames["15m"][["ts", "open", "high", "low", "close"]],
                      np.array([start_ms]), np.array([0.0001]))


@pytest.mark.parametrize("opts", [{"exit": "fixed"}, {"exit": "trail", "trail_mult": 2.0},
                                  {"exit": "trail", "entry": "limit", "limit_offset_atr": 0.25, "limit_expiry_h": 3}])
def test_simulate_runs_and_accounts_for_costs(cfg, opts):
    start = 1_700_006_400_000 - (1_700_006_400_000 % 86_400_000)
    n = 4 * 24 * 300  # 300 days of 15m
    rng = np.random.default_rng(1)
    drift = np.where(np.arange(n) % 4000 < 2000, 0.0004, -0.0004)  # alternating trends
    closes = 100 * np.cumprod(1 + drift + rng.normal(0, 0.002, n))
    d = synthetic_data("BTC/USDC:USDC", closes, start)
    lo, hi = start + 210 * 86_400_000, start + n * BAR_MS
    sc = Scanner({**cfg.scanner, "chaos_atr_pct": 1, "playbooks": ["trend_htf", "vol_breakout"]})
    setups = scan_history(d, sc, lo, hi, 0.5e-4)
    assert setups and all(lo <= s.ts < hi and s.ts % DECIDE_MS == 0 for s in setups)
    r = simulate("t", cfg, {"BTC/USDC:USDC": d}, setups, "standard", lo, hi, 0.5e-4, opts)
    m = r.metrics()
    assert m["trades"] > 0 and m["fees"] > 0
    assert all(t["closed"] >= t["opened"] for t in r.trades)
    assert abs(r.equity.iloc[-1] - (200 + sum(t["net_pnl"] for t in r.trades))) < 1e-6
    if opts.get("exit") == "trail":
        assert not any(t["reason"] == "target" for t in r.trades)
    if opts.get("entry") == "limit":
        assert r.limits_placed > 0 and 0 < r.limits_filled <= r.limits_placed


def test_daily_filter_blocks_counter_trend():
    over = {"1h__compressed": 1, "1h__close": 106, "1h__vol_ratio": 2}
    p = {**P, "daily_filter": True}
    f = base_f(**over)
    assert "vol_breakout" not in names(f, p)                       # no daily data -> no trade
    f["1d"] = {"close": 100, "sma200": 90}
    assert names(f, p)["vol_breakout"].direction == "long"          # daily uptrend: long allowed
    f["1d"] = {"close": 80, "sma200": 90}
    assert "vol_breakout" not in names(f, p)                        # daily downtrend: long blocked


def _id_f(**over):
    f = base_f(**over)
    f["4h"].update(ema20=105, ema50=100)
    f["1d"] = {"close": 100, "sma200": 90}
    f["15m"].update(prev_close=99.5, low3=99.0, high3=101, touch_vwap_lo3=0, touch_vwap_hi3=0, utc_hour=10)
    return f


def test_intraday_setups_follow_the_higher_timeframe():
    p = {**P, "playbooks": ["id_pullback", "id_asia_break", "id_failed_break", "id_flush"]}
    f = _id_f(**{"15m__touch_lo3": 1, "15m__close": 100.5, "15m__ema20": 100})
    assert names(f, p)["id_pullback"].direction == "long"
    f["1d"]["close"] = 80                                         # daily downtrend: no long pullback
    assert "id_pullback" not in names(f, p)
    f = _id_f(**{"15m__close": 103, "15m__asia_hi": 102, "15m__asia_lo": 98, "15m__vol_ratio": 2})
    f["15m"]["prev_close"] = 101.5
    assert names(f, p)["id_asia_break"].direction == "long"
    f["15m"]["utc_hour"] = 3                                      # still inside the Asia session
    assert "id_asia_break" not in names(f, p)
    f = _id_f(**{"1h__low": 94, "1h__ll20": 95, "1h__close": 99, "1h__close_pos": 0.8, "1h__vol_ratio": 1.5})
    assert names(f, p)["id_failed_break"].direction == "long"


def test_intraday_plan_structure_stop_partial_and_trail():
    from crypto_desk.planner import intraday_plan
    f = _id_f(**{"15m__atr": 1.0, "1h__atr": 2.0})
    sd = {"symbol": "BTC", "direction": "long", "playbook": "id_pullback", "score": 0.7, "reasons": [], "features": f}
    p = intraday_plan(sd, "limit")
    assert p.limit_price == pytest.approx(99.9) and p.stop == pytest.approx(98.75)
    assert p.tp1 == pytest.approx(99.9 + 1.5 * (99.9 - 98.75)) and p.tp1_frac == 0.5
    assert p.trail_mult == 2.0 and p.trail_atr == 2.0 and p.max_hold_h == 24 and p.target is None
