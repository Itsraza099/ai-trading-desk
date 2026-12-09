"""Daily trend following on BTC and ETH perps. Free, no AI.

PRE-DECLARED VARIANTS (fixed before any results were seen, committed before the first run):

  signal       rule (evaluated on the daily close, traded at the next daily open)
  sma100       long while close > 100-day simple moving average
  sma200       long while close > 200-day simple moving average
  donchian20   enter long on a close above the prior 20-day high, exit on a close below the prior 10-day low
  donchian50   enter long on a close above the prior 50-day high, exit on a close below the prior 25-day low

  each in two directions:
  long_flat        longs only, otherwise in cash
  long_flat_short  shorts on the mirror-image rule (close < SMA, or breakdown below the prior N-day low)

  = 8 variants. Same settings for all of them, nothing tuned:
  - Capital split 50/50 between BTC and ETH (each coin is its own sleeve).
  - Volatility-targeted size at entry: notional = sleeve equity x min(50% / 30-day annualised volatility, 2).
    So max 2x leverage (the standard profile's phase-1 leverage).
  - ATR trailing stop: 3 x ATR(20) from the best close, only ever tightens. After a stop-out the sleeve
    stays flat until the signal switches off and back on (no instant re-entry).
  - Costs: Hyperliquid taker fee 0.045% + 3bps slippage on every entry and exit (market orders, conservative),
    funding from Binance's historical rates (longs pay positive funding), isolated-margin liquidation check.
  - Minimum order value $10 (Hyperliquid): smaller entries are skipped.
  - The account-level daily/weekly loss limits and kill switch are NOT applied here (see report).

Benchmarks: buy-and-hold BTC, ETH, and 50/50 BTC+ETH.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import history
from .config import Config
from .simulator import liquidation_price

SIGNALS = ("sma100", "sma200", "donchian20", "donchian50")
DIRECTIONS = ("long_flat", "long_flat_short")
VARIANTS = [f"{s}|{d}" for s in SIGNALS for d in DIRECTIONS]
# Added 7 Dec 2026 to test FASTER entries (declared before running): 50-day average, and a 20-day
# breakout taken only while above the 200-day average (exit on a 10-day low or a close below the 200-day).
FAST_VARIANTS = ["sma50|long_flat", "donchian20f|long_flat"]
# Added 7 Dec 2026, declared BEFORE running (research-suggested, not tuned on our data):
#  blend_50_100_200: each coin's half split in thirds, one third per horizon (50/100/200-day average, long or cash),
#                    each third with its own sizing and 3x ATR trailing stop -> exposure 0, 1/3, 2/3 or full.
#  x10_40: long while the 10-day average is above the 40-day average, else cash.
BLEND = ("sma50|long_flat", "sma100|long_flat", "sma200|long_flat")
NEXT_VARIANTS = ["blend_50_100_200|long_flat", "x10_40|long_flat"]


def run_blend(frames, start, end, balance: float = 200.0, taker: float = 0.00045, min_notional: float = 10.0) -> dict:
    """Three independent thirds (50/100/200-day rules), each with a third of the money; results added up."""
    parts = [run_variant(v, frames, start, end, balance / len(BLEND), taker, min_notional) for v in BLEND]
    return {"variant": "blend_50_100_200|long_flat", "equity": sum(p["equity"] for p in parts),
            "trades": [t for p in parts for t in p["trades"]], "fees": sum(p["fees"] for p in parts),
            "funding": sum(p["funding"] for p in parts), "skipped_small": sum(p["skipped_small"] for p in parts)}
TARGET_VOL = 0.50
MAX_LEV = 2.0
TRAIL_ATR = 3.0
SLIP = 3 / 1e4
LOT = {"BTC": 0.00001, "ETH": 0.0001}
MMR = {"BTC": 0.0125, "ETH": 0.02}


def daily_frame(cfg: Config, coin: str, start_ms: int, end_ms: int) -> pd.DataFrame:
    cache = cfg.root / "data" / "history"
    sym = f"{coin}/USDT:USDT"
    d = history.candles("binanceusdm", sym, "1d", start_ms, end_ms, cache)
    fd = history.funding("binanceusdm", sym, start_ms, end_ms, cache)
    fd["day"] = pd.to_datetime(fd["ts"], unit="ms", utc=True).dt.floor("D")
    d["funding_day"] = fd.groupby("day")["rate"].sum().reindex(d.index).fillna(0.0)  # sum of 8h rates that day
    return add_indicators(d)


def add_indicators(d: pd.DataFrame) -> pd.DataFrame:
    d = d.copy()
    c = d["close"]
    d["sma10"] = c.rolling(10).mean()
    d["sma40"] = c.rolling(40).mean()
    d["sma50"] = c.rolling(50).mean()
    d["sma100"] = c.rolling(100).mean()
    d["sma200"] = c.rolling(200).mean()
    for n in (10, 20, 25, 50):
        d[f"hi{n}"] = d["high"].rolling(n).max().shift()
        d[f"lo{n}"] = d["low"].rolling(n).min().shift()
    prev = c.shift()
    tr = pd.concat([d["high"] - d["low"], (d["high"] - prev).abs(), (d["low"] - prev).abs()], axis=1).max(axis=1)
    d["atr20"] = tr.ewm(alpha=1 / 20, adjust=False).mean()
    d["vol30"] = c.pct_change().rolling(30).std() * math.sqrt(365)
    return d


def raw_signal(signal: str, row, state: int, shorts: bool) -> int:
    """Desired position (-1/0/1) after this day's close, given the current one."""
    c = row.close
    if signal == "x10_40":        # 10-day average above the 40-day average
        if row.sma10 > row.sma40:
            return 1
        return -1 if shorts and row.sma10 < row.sma40 else 0
    if signal == "donchian20f":   # 20-day breakout, but only while above the 200-day average
        if state == 1:
            return 0 if (c < row.lo10 or c < row.sma200) else 1
        if state == -1:
            return 0 if (c > row.hi10 or c > row.sma200) else -1
        if c > row.hi20 and c > row.sma200:
            return 1
        if shorts and c < row.lo20 and c < row.sma200:
            return -1
        return 0
    if signal.startswith("sma"):
        ma = getattr(row, signal)
        if c > ma:
            return 1
        return -1 if shorts and c < ma else 0
    n = int(signal[8:])
    hi_in, lo_in = getattr(row, f"hi{n}"), getattr(row, f"lo{n}")
    hi_out, lo_out = getattr(row, f"hi{n // 2}"), getattr(row, f"lo{n // 2}")
    if state == 1:
        return 0 if c < lo_out else 1
    if state == -1:
        return 0 if c > hi_out else -1
    if c > hi_in:
        return 1
    if shorts and c < lo_in:
        return -1
    return 0


@dataclass
class Sleeve:
    coin: str
    pos: int = 0
    qty: float = 0.0
    entry: float = 0.0
    stop: float = 0.0
    liq: float = 0.0
    margin: float = 0.0
    blocked: int = 0      # direction blocked after a stop-out until the signal resets
    trades: int = 0


def run_variant(variant: str, frames: dict[str, pd.DataFrame], start: pd.Timestamp, end: pd.Timestamp,
                balance: float = 200.0, taker: float = 0.00045, min_notional: float = 10.0) -> dict:
    signal, direction = variant.split("|")
    shorts = direction == "long_flat_short"
    idx = frames["BTC"].index
    idx = idx[(idx >= start) & (idx < end)]
    for f in frames.values():
        idx = idx.intersection(f.index)
    cash = balance
    sl = {c: Sleeve(c) for c in frames}
    fees = funding = 0.0
    eq_curve, trades, skipped_small = [], [], 0
    want = {c: 0 for c in frames}
    rows = {c: frames[c].loc[idx] for c in frames}

    def equity(px: dict) -> float:
        return cash + sum(s.margin + s.pos * s.qty * (px[s.coin] - s.entry) for s in sl.values() if s.pos)

    def close(s: Sleeve, price: float, day, reason: str):
        nonlocal cash, fees
        px = price * (1 - SLIP * s.pos)
        fee = s.qty * px * taker
        pnl = s.pos * s.qty * (px - s.entry)
        if reason == "liquidation":
            pnl, fee = -s.margin, 0.0
        cash += s.margin + pnl - fee
        fees += fee
        trades.append({"coin": s.coin, "side": s.pos, "entry": s.entry, "exit": px, "closed": day,
                       "reason": reason, "pnl": pnl - fee})
        s.pos, s.qty, s.margin = 0, 0.0, 0.0

    for i, day in enumerate(idx):
        px_open = {c: float(rows[c].loc[day, "open"]) for c in sl}
        # 1) execute yesterday's decisions at today's open
        for c, s in sl.items():
            w = want[c]
            if w == s.pos:
                continue
            if s.pos:
                close(s, px_open[c], day, "signal")
            if w:
                r = rows[c].loc[day]
                prev = rows[c].iloc[i - 1] if i else r
                eq = equity(px_open)
                vol = float(prev.vol30) if prev.vol30 > 0 else 1.0
                notional = 0.5 * eq * min(TARGET_VOL / vol, MAX_LEV)
                px = px_open[c] * (1 + SLIP * w)
                qty = math.floor(notional / px / LOT[c]) * LOT[c]
                if qty * px < min_notional:
                    skipped_small += 1
                    continue
                lev = MAX_LEV
                margin = qty * px / lev
                fee = qty * px * taker
                cash -= margin + fee
                fees += fee
                s.pos, s.qty, s.entry, s.margin = w, qty, px, margin
                s.stop = px - w * TRAIL_ATR * float(prev.atr20)
                s.liq = liquidation_price("long" if w == 1 else "short", px, lev, MMR[c])
                s.trades += 1
        # 2) intraday: liquidation / trailing stop on today's range
        for c, s in sl.items():
            if not s.pos:
                continue
            r = rows[c].loc[day]
            lo, hi, op = float(r.low), float(r.high), float(r.open)
            if (s.pos == 1 and lo <= s.liq) or (s.pos == -1 and hi >= s.liq):
                close(s, s.liq, day, "liquidation")
                s.blocked = 0
            elif (s.pos == 1 and lo <= s.stop) or (s.pos == -1 and hi >= s.stop):
                d = s.pos
                fill = min(s.stop, op) if d == 1 else max(s.stop, op)
                close(s, fill, day, "stop")
                s.blocked = d
        # 3) funding for positions held through the day (8h rates summed; longs pay positive)
        px_close = {c: float(rows[c].loc[day, "close"]) for c in sl}
        for c, s in sl.items():
            if s.pos:
                pay = s.pos * s.qty * px_close[c] * float(rows[c].loc[day, "funding_day"])
                cash -= pay
                funding += pay
        # 4) decide for tomorrow on today's close; ratchet trailing stops
        for c, s in sl.items():
            r = rows[c].loc[day]
            if pd.isna(r.sma200) or pd.isna(r.hi50) or pd.isna(r.vol30):
                want[c] = 0
                continue
            w = raw_signal(signal, r, s.pos, shorts)
            if s.blocked:
                if w != s.blocked:
                    s.blocked = 0
                else:
                    w = 0
            want[c] = w
            if s.pos:
                new = float(r.close) - s.pos * TRAIL_ATR * float(r.atr20)
                s.stop = max(s.stop, new) if s.pos == 1 else min(s.stop, new)
        eq_curve.append((day, equity(px_close)))
    last = {c: float(rows[c].iloc[-1].close) for c in sl}
    for s in sl.values():
        if s.pos:
            close(s, last[s.coin], idx[-1], "end_of_test")
    eq = pd.Series(dict(eq_curve))
    eq.iloc[-1] = cash
    return {"variant": variant, "equity": eq, "trades": trades, "fees": fees, "funding": funding,
            "skipped_small": skipped_small}


def stats(eq: pd.Series, n_trades: int = 0) -> dict:
    years = (eq.index[-1] - eq.index[0]).days / 365.25
    total = eq.iloc[-1] / eq.iloc[0] - 1
    cagr = (eq.iloc[-1] / eq.iloc[0]) ** (1 / years) - 1 if years > 0 and eq.iloc[-1] > 0 else -1.0
    dd = float((eq / eq.cummax() - 1).min())
    return {"total_return_pct": round(total * 100, 1), "cagr_pct": round(cagr * 100, 1),
            "max_drawdown_pct": round(dd * 100, 1),
            "return_per_drawdown": round(cagr / abs(dd), 2) if dd < 0 else None,
            "trades_per_year": round(n_trades / years, 1) if years else None}


def hold_curve(frames: dict[str, pd.DataFrame], coins: list[str], idx, balance=200.0, taker=0.00045) -> pd.Series:
    parts = []
    for c in coins:
        cl = frames[c].loc[idx, "close"]
        parts.append(balance / len(coins) * (1 - taker) * cl / float(frames[c].loc[idx[0], "open"]))
    return sum(parts)


def yearly_returns(eq: pd.Series) -> dict[str, float]:
    out = {}
    for y, g in eq.groupby(eq.index.year):
        prev = eq[eq.index < g.index[0]]
        base = prev.iloc[-1] if len(prev) else g.iloc[0]
        out[str(y)] = round((g.iloc[-1] / base - 1) * 100, 1)
    return out


def run_daily_backtest(cfg: Config, start: str = "2020-07-01", out_dir: Path | None = None) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    end_ms = int(datetime.now(timezone.utc).timestamp() * 1000)
    hist_start = int(datetime(2019, 9, 1, tzinfo=timezone.utc).timestamp() * 1000)
    frames = {c: daily_frame(cfg, c, hist_start, end_ms) for c in ("BTC", "ETH")}
    s0 = pd.Timestamp(start, tz="UTC")
    s1 = min(f.index[-1] for f in frames.values()) + pd.Timedelta(days=1)
    bal = float(cfg.sim["starting_balance"])
    taker = cfg.sim["taker_fee"]
    out_dir = out_dir or cfg.root / "data" / "backtests" / ("daily-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M"))
    out_dir.mkdir(parents=True, exist_ok=True)

    rows, curves, yearly, all_trades = [], {}, {}, []
    for v in VARIANTS:
        r = run_variant(v, frames, s0, s1, bal, taker, cfg.sim.get("min_notional", 10))
        curves[v] = r["equity"]
        rows.append({"variant": v, **stats(r["equity"], len(r["trades"])), "fees": round(r["fees"], 2),
                     "funding": round(r["funding"], 2), "skipped_below_min": r["skipped_small"]})
        yearly[v] = yearly_returns(r["equity"])
        all_trades += [{**t, "variant": v} for t in r["trades"]]
    idx = curves[VARIANTS[0]].index
    for name, coins in (("hold_BTC", ["BTC"]), ("hold_ETH", ["ETH"]), ("hold_50_50", ["BTC", "ETH"])):
        h = hold_curve(frames, coins, idx, bal, taker)
        curves[name] = h
        rows.append({"variant": name, **stats(h, 1)})
        yearly[name] = yearly_returns(h)
    res = pd.DataFrame(rows)
    yr = pd.DataFrame(yearly).T
    res.to_csv(out_dir / "daily_results.csv", index=False)
    yr.to_csv(out_dir / "daily_by_year.csv")
    pd.DataFrame(all_trades).to_csv(out_dir / "daily_trades.csv", index=False)

    # walk-forward: each year pick the variant with the best return-per-drawdown over ALL prior years
    wf, years = [], list(yr.columns)
    chained = [(idx[0], bal)]
    for i, y in enumerate(years[1:], start=1):
        prior_end = pd.Timestamp(f"{y}-01-01", tz="UTC")
        best, best_score = None, -1e9
        for v in VARIANTS:
            sc = stats(curves[v][curves[v].index < prior_end])["return_per_drawdown"] or -1e9
            if sc > best_score:
                best, best_score = v, sc
        ret = yr.loc[best, y]
        chained.append((pd.Timestamp(f"{y}-12-31", tz="UTC"), chained[-1][1] * (1 + ret / 100)))
        wf.append({"year": y, "picked": best, "prior_return_per_dd": best_score, "return_pct": ret,
                   "hold_BTC_pct": yr.loc["hold_BTC", y], "hold_50_50_pct": yr.loc["hold_50_50", y]})
    wfd = pd.DataFrame(wf)
    wfd.to_csv(out_dir / "daily_walk_forward.csv", index=False)
    # walk-forward equity at daily resolution for a fair drawdown figure
    wf_daily = []
    level = bal
    for i, y in enumerate(years[1:]):
        v = wfd.iloc[i].picked
        seg = curves[v][curves[v].index.year == int(y)]
        prev = curves[v][curves[v].index < seg.index[0]]
        base = prev.iloc[-1] if len(prev) else seg.iloc[0]
        wf_daily.append(level * seg / base)
        level = float(level * seg.iloc[-1] / base)
    wfc = pd.concat(wf_daily) if wf_daily else pd.Series(dtype=float)
    wf_stats = stats(wfc) if len(wfc) else {}
    first_wf_day = wfc.index[0] if len(wfc) else idx[0]
    bench_wf = {n: stats(curves[n][curves[n].index >= first_wf_day]) for n in ("hold_BTC", "hold_ETH", "hold_50_50")}

    fig, ax = plt.subplots(figsize=(12, 6))
    for v in VARIANTS:
        ax.plot(curves[v].index, curves[v].to_numpy(), lw=1, label=v)
    for n, ls in (("hold_BTC", "--"), ("hold_50_50", ":")):
        ax.plot(curves[n].index, curves[n].to_numpy(), ls, color="black", lw=1.6, label=n)
    if len(wfc):
        ax.plot(wfc.index, wfc.to_numpy(), color="red", lw=2.2, label="walk-forward pick")
    ax.set_yscale("log")
    ax.set_title(f"Daily trend following vs holding, start {bal:.0f} USD (log scale), Hyperliquid costs")
    ax.legend(fontsize=7, ncol=3)
    fig.tight_layout()
    fig.savefig(out_dir / "daily_equity.png", dpi=110)
    plt.close(fig)

    lines = ["# Daily trend-following backtest", "",
             f"{idx[0]:%Y-%m-%d} to {idx[-1]:%Y-%m-%d}, start {bal:.0f} USD, BTC+ETH 50/50, Hyperliquid costs, no AI.",
             "Variants were fixed before any results (see daily_trend.py docstring).", "",
             "## Whole period", "```", res.to_string(index=False), "```", "",
             "## Return % by year", "```", yr.to_string(), "```", "",
             "## Walk-forward (pick by best return-per-drawdown over all prior years)", "```",
             wfd.to_string(index=False), "```", "",
             f"Walk-forward chained: {wf_stats}",
             f"Holding over the same walk-forward years: {bench_wf}", ""]
    (out_dir / "summary.md").write_text("\n".join(lines))
    return out_dir
