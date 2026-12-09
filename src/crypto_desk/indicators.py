"""Milestone 2a: technical indicators (pure pandas)."""
from __future__ import annotations

import numpy as np
import pandas as pd


def ema(s: pd.Series, n: int) -> pd.Series:
    return s.ewm(span=n, adjust=False).mean()


def rsi(close: pd.Series, n: int = 14) -> pd.Series:
    d = close.diff()
    up = d.clip(lower=0).ewm(alpha=1 / n, adjust=False).mean()
    dn = (-d.clip(upper=0)).ewm(alpha=1 / n, adjust=False).mean()
    out = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    out = out.mask(dn == 0, 100.0)
    return out.mask((dn == 0) & (up == 0), 50.0)


def macd(close: pd.Series, fast=12, slow=26, signal=9) -> pd.DataFrame:
    line = ema(close, fast) - ema(close, slow)
    sig = ema(line, signal)
    return pd.DataFrame({"macd": line, "signal": sig, "hist": line - sig})


def atr(df: pd.DataFrame, n: int = 14) -> pd.Series:
    prev = df["close"].shift()
    tr = pd.concat([df["high"] - df["low"], (df["high"] - prev).abs(), (df["low"] - prev).abs()], axis=1).max(axis=1)
    return tr.ewm(alpha=1 / n, adjust=False).mean()


def vwap(df: pd.DataFrame) -> pd.Series:
    """Session VWAP anchored at 00:00 UTC each day."""
    tp = (df["high"] + df["low"] + df["close"]) / 3
    day = df.index.floor("D")
    pv = (tp * df["volume"]).groupby(day).cumsum()
    vol = df["volume"].groupby(day).cumsum()
    return pv / vol.replace(0, np.nan)


def volume_ratio(df: pd.DataFrame, n: int = 20) -> pd.Series:
    """Volume vs the average of the previous n candles."""
    return df["volume"] / df["volume"].shift().rolling(n).mean()


def support_resistance(df: pd.DataFrame, window: int = 5, tolerance: float = 0.003,
                       max_levels: int = 6) -> dict[str, list[float]]:
    """Swing-pivot levels clustered within `tolerance` (fraction of price)."""
    h, l = df["high"].to_numpy(), df["low"].to_numpy()
    pivots: list[float] = []
    for i in range(window, len(df) - window):
        if h[i] == h[i - window:i + window + 1].max():
            pivots.append(h[i])
        if l[i] == l[i - window:i + window + 1].min():
            pivots.append(l[i])
    pivots.sort()
    clusters: list[list[float]] = []
    for p in pivots:
        if clusters and abs(p - np.mean(clusters[-1])) / p <= tolerance:
            clusters[-1].append(p)
        else:
            clusters.append([p])
    levels = sorted(clusters, key=len, reverse=True)[:max_levels * 2]
    price = float(df["close"].iloc[-1])
    lv = [float(np.mean(c)) for c in levels]
    sup = sorted([x for x in lv if x < price], reverse=True)[:max_levels]
    res = sorted([x for x in lv if x >= price])[:max_levels]
    return {"support": sup, "resistance": res}


def enrich(df: pd.DataFrame) -> pd.DataFrame:
    """Add every column the scanner reads. Used identically by the live desk and the backtester."""
    out = df.copy()
    c = out["close"]
    for n in (20, 50, 200):
        out[f"ema{n}"] = ema(c, n)
    out["sma200"] = c.rolling(200).mean()
    out["rsi"] = rsi(c)
    out = out.join(macd(c))
    out["atr"] = atr(out)
    out["vwap"] = vwap(out)
    out["vol_ratio"] = volume_ratio(out)
    prev_atr = out["atr"].shift()
    rng = (out["high"] - out["low"]).replace(0, np.nan)
    out["atr_pct"] = out["atr"] / c
    out["atr_pct_med"] = out["atr_pct"].rolling(500, min_periods=200).median()
    out["atr_rank100"] = out["atr"].rolling(100).rank(pct=True)
    out["touch_lo3"] = (out["low"] <= out["ema20"]).astype(float).rolling(3).max()
    out["touch_hi3"] = (out["high"] >= out["ema20"]).astype(float).rolling(3).max()
    out["hh20"] = out["high"].rolling(20).max().shift()
    out["ll20"] = out["low"].rolling(20).min().shift()
    out["hh55"] = out["high"].rolling(55).max().shift()
    out["ll55"] = out["low"].rolling(55).min().shift()
    out["compressed"] = (out["atr_rank100"] < 0.2).astype(float).rolling(12).max()  # quiet within last 12 bars
    out["body_atr"] = (c - out["open"]) / prev_atr
    out["range_atr"] = (out["high"] - out["low"]) / prev_atr
    out["close_pos"] = (c - out["low"]) / rng
    # intraday helpers
    out["prev_close"] = c.shift()
    out["low3"] = out["low"].rolling(3).min()
    out["high3"] = out["high"].rolling(3).max()
    out["touch_vwap_lo3"] = (out["low"] <= out["vwap"]).astype(float).rolling(3).max()
    out["touch_vwap_hi3"] = (out["high"] >= out["vwap"]).astype(float).rolling(3).max()
    if len(out) > 2 and (out.index[1] - out.index[0]) <= pd.Timedelta(minutes=15):
        out = out.join(asia_range(out))
    return out


def asia_range(df: pd.DataFrame) -> pd.DataFrame:
    """Asia session (00:00-08:00 UTC) high/low for each day, known only from 08:00 UTC onwards."""
    day = df.index.floor("D")
    in_asia = df.index.hour < 8
    hi = df["high"].where(in_asia).groupby(day).transform("max")
    lo = df["low"].where(in_asia).groupby(day).transform("min")
    known = ~in_asia
    return pd.DataFrame({"asia_hi": hi.where(known), "asia_lo": lo.where(known),
                         "utc_hour": pd.Series(df.index.hour, index=df.index).astype(float)}, index=df.index)


FEATURE_COLS = ("open", "high", "low", "close", "ema20", "ema50", "ema200", "rsi", "macd", "hist", "atr", "vwap",
                "vol_ratio", "atr_pct", "atr_pct_med", "atr_rank100", "touch_lo3", "touch_hi3", "hh20", "ll20", "hh55", "ll55",
                "compressed", "body_atr", "range_atr", "close_pos", "sma200", "prev_close", "low3", "high3",
                "touch_vwap_lo3", "touch_vwap_hi3", "asia_hi", "asia_lo", "utc_hour")
