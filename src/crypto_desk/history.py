"""Free historical data download with a local parquet cache (data/history, git-ignored).

Default source is Binance USD-M futures (deepest free history). Public endpoints only.
"""
from __future__ import annotations

import logging
import time
from pathlib import Path

import ccxt
import pandas as pd

from .feed import TF_MS

log = logging.getLogger(__name__)


def _ex(exchange_id: str):
    return getattr(ccxt, exchange_id)({"enableRateLimit": True, "timeout": 20_000})


def _cache(cache_dir: Path, exchange_id: str, symbol: str, kind: str) -> Path:
    safe = symbol.replace("/", "").replace(":", "_")
    return cache_dir / f"{exchange_id}_{safe}_{kind}.parquet"


def _retry(fn, *a, **kw):
    for i in range(5):
        try:
            return fn(*a, **kw)
        except (ccxt.NetworkError, ccxt.ExchangeNotAvailable, ccxt.RequestTimeout):
            if i == 4:
                raise
            time.sleep(2 ** i)


def candles(exchange_id: str, symbol: str, tf: str, start_ms: int, end_ms: int, cache_dir: Path) -> pd.DataFrame:
    """OHLCV for [start_ms, end_ms). Cached; only missing ranges at either end are fetched."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = _cache(cache_dir, exchange_id, symbol, tf)
    df = pd.read_parquet(path) if path.exists() else pd.DataFrame(columns=["ts", "open", "high", "low", "close", "volume"])
    ex = _ex(exchange_id)
    step = TF_MS[tf]
    have_lo = int(df["ts"].min()) if len(df) else None
    have_hi = int(df["ts"].max()) if len(df) else None
    ranges = []
    if have_lo is None:
        ranges.append((start_ms, end_ms))
    else:
        if start_ms < have_lo:
            ranges.append((start_ms, have_lo))
        if have_hi + step < end_ms:
            ranges.append((have_hi + step, end_ms))
    new = []
    for lo, hi in ranges:
        since = lo
        while since < hi:
            rows = _retry(ex.fetch_ohlcv, symbol, tf, since=since, limit=1000)
            rows = [r for r in rows if r[0] < hi]
            if not rows:
                break
            new.extend(rows)
            since = rows[-1][0] + step
        log.info("%s %s %s: fetched %d candles", exchange_id, symbol, tf, len(new))
    if new:
        df = pd.concat([df, pd.DataFrame(new, columns=df.columns)]).drop_duplicates("ts").sort_values("ts")
        df.to_parquet(path, index=False)
    # drop the still-forming last candle if any
    now = int(time.time() * 1000)
    df = df[(df["ts"] >= start_ms) & (df["ts"] < end_ms) & (df["ts"] + step <= now)].copy()
    df["ts"] = df["ts"].astype("int64")
    for c in ("open", "high", "low", "close", "volume"):       # a first download starts from an empty frame
        df[c] = df[c].astype(float)
    df["time"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    return df.set_index("time")


def funding(exchange_id: str, symbol: str, start_ms: int, end_ms: int, cache_dir: Path) -> pd.DataFrame:
    """Funding rate history (ts, rate). Cached."""
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = _cache(cache_dir, exchange_id, symbol, "funding")
    df = pd.read_parquet(path) if path.exists() else pd.DataFrame(columns=["ts", "rate"])
    since = int(df["ts"].max()) + 1 if len(df) and df["ts"].min() <= start_ms else start_ms
    ex = _ex(exchange_id)
    new = []
    while since < end_ms:
        rows = _retry(ex.fetch_funding_rate_history, symbol, since=since, limit=1000)
        rows = [(int(r["timestamp"]), float(r["fundingRate"])) for r in rows if r["timestamp"] < end_ms]
        if not rows:
            break
        new.extend(rows)
        since = rows[-1][0] + 1
    if new:
        df = pd.concat([df, pd.DataFrame(new, columns=["ts", "rate"])]).drop_duplicates("ts").sort_values("ts")
        df.to_parquet(path, index=False)
    df = df[(df["ts"] >= start_ms) & (df["ts"] < end_ms)].copy()
    df["ts"] = df["ts"].astype("int64")
    return df.reset_index(drop=True)
