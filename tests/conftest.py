import time
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from crypto_desk.config import load_config
from crypto_desk.feed import TF_MS, MarketSpec, Snapshot, ohlcv_frame

SPEC = MarketSpec("BTC/USDT:USDT", contract_size=0.001, tick_size=0.1, maintenance_margin=0.004, max_leverage=125)


def make_candles(closes, tf="1m", end_ms=None, vol=100.0, wick=0.001):
    step = TF_MS[tf]
    end_ms = end_ms or (int(time.time() * 1000) // step) * step
    n = len(closes)
    rows, prev = [], closes[0]
    for i, c in enumerate(closes):
        o = prev
        rows.append([end_ms - (n - 1 - i) * step, o, max(o, c) * (1 + wick), min(o, c) * (1 - wick), c, vol])
        prev = c
    return rows


FIXED_NOW_MS = 1_796_472_000_000   # 2026-12-05 12:00 UTC: keeps session-VWAP tests away from the 00:00 reset


def make_snapshot(closes_by_tf: dict, last=None, bid=None, ask=None, funding=0.0001, oi=1000.0, spec=SPEC, now_ms=None):
    now_ms = now_ms or FIXED_NOW_MS
    candles = {tf: ohlcv_frame(make_candles(c, tf, end_ms=(now_ms // TF_MS[tf]) * TF_MS[tf])) for tf, c in closes_by_tf.items()}
    last = last or float(candles["1m"]["close"].iloc[-1])
    return Snapshot(symbol=spec.symbol, ts=now_ms, candles=candles, last=last, bid=bid or last * 0.99995,
                    ask=ask or last * 1.00005, bid_size=1, ask_size=1, funding_rate=funding, next_funding_ts=None,
                    open_interest=oi, spec=spec)


def trend(start, pct_per_bar, n, noise=0.0, seed=0):
    rng = np.random.default_rng(seed)
    x = start * np.cumprod(1 + pct_per_bar + rng.normal(0, noise, n))
    return list(x)


@pytest.fixture
def cfg(tmp_path):
    c = load_config()
    c.root = tmp_path          # keep every test's data files (daily, AI memory, charts) out of the real data/
    c.raw["ai"] = {**c.raw.get("ai", {}), "mode": "stub", "chart_images": False,
                   "news": {"enabled": False}}       # no network in tests
    c.raw["intraday"] = {**c.raw["intraday"], "brief_fetch": False, "macro_calendar": False, "starting_balance": 200}
    # tests were written around 200 USD accounts; the live paper accounts run on 2,000 (7 Dec 2026)
    c.raw["simulator"] = {**c.raw["simulator"], "starting_balance": 200.0}
    c.raw["daily"] = {**c.raw["daily"], "starting_balance": 200}
    c.raw["paths"] = {**c.raw["paths"], "db": str(tmp_path / "t.db"), "events": str(tmp_path / "events.yaml")}
    return c
