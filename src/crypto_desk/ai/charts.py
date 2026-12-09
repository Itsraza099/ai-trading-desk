"""Chart images for the chart-reading analyst: daily (with 50/200-day averages) and 4h (with EMA 20/50)."""
from __future__ import annotations

import io

import matplotlib

matplotlib.use("Agg")
import mplfinance as mpf  # noqa: E402
import pandas as pd  # noqa: E402


def _png(df: pd.DataFrame, title: str, mavs: tuple, n: int) -> bytes:
    d = df.tail(n)[["open", "high", "low", "close", "volume"]].rename(columns=str.capitalize)
    buf = io.BytesIO()
    mpf.plot(d, type="candle", mav=mavs, volume=True, style="yahoo", title=title, figsize=(12.8, 7.2),
             savefig=dict(fname=buf, format="png", dpi=100))   # 1280 x 720
    return buf.getvalue()


def chart_set(coin: str, daily: pd.DataFrame, h4: pd.DataFrame | None = None) -> list[bytes]:
    """Two PNGs: 1 year of daily candles (50/200-day MAs) and ~3 weeks of 4h candles (20/50 MAs)."""
    imgs = [_png(daily, f"{coin} daily (MA50, MA200)", (50, 200), 365)]
    if h4 is not None and len(h4) > 60:
        imgs.append(_png(h4, f"{coin} 4h (MA20, MA50)", (20, 50), 120))
    return imgs


def intraday_set(coin: str, frames: dict[str, pd.DataFrame]) -> list[bytes]:
    """4h, 1h and 15m candles (last 120 bars each) with 20/50 moving averages and volume."""
    out = []
    for tf in ("4h", "1h", "15m"):
        df = frames.get(tf)
        if df is not None and len(df) > 60:
            out.append(_png(df, f"{coin} {tf} (MA20, MA50)", (20, 50), 120))
    return out
