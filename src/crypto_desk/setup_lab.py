"""Setup lab: the pre-registered intraday setup study of 8 Dec 2026.

Rules, grid, costs and pass criteria are fixed in docs/backtests/2026-12-08-setup-lab-preregistration.md
(committed before any result). Research only: nothing here touches the live desk.

Run:  uv run python -m crypto_desk.setup_lab          (free: cached Binance history, no AI)

The trade engine mirrors simulator.PaperExchange.on_candle for one position on 15m bars:
stop first (worst case), then the 50% take-profit at 1.5R with stop to breakeven, then the time exit at
the bar close, then the trailing stop (best high/low -/+ 2 x 1h ATR, only ever tightens).
"""
from __future__ import annotations

import itertools
import math
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

M15, H1, H4, D1 = 15 * 60_000, 3_600_000, 4 * 3_600_000, 86_400_000
TF_MS = {"15m": M15, "1h": H1, "4h": H4, "1d": D1}
COINS = ("BTC", "ETH", "SOL")
IS_START, IS_END, OOS_END = "2020-07-01", "2024-01-01", "2026-12-07"
OOS_YEARS = (2024, 2025, 2026)

# execution (Hyperliquid fees from config; constants below are the pre-registered ones)
SLIP = 3 / 1e4 + 0.5 / 1e4
LIMIT_OFFSET_ATR15, LIMIT_BARS = 0.1, 4
TP1_R, TP1_FRAC, TRAIL_ATR1H = 1.5, 0.5, 2.0
RISK, CAP = 0.01, 5.0


def ms(s: str) -> int:
    return int(datetime.fromisoformat(s).replace(tzinfo=timezone.utc).timestamp() * 1000)


# ---------------------------------------------------------------------------------------- data
def ema(s, n):
    return s.ewm(span=n, adjust=False).mean()


def wilder(s, n):
    return s.ewm(alpha=1 / n, adjust=False).mean()


def enrich(df: pd.DataFrame, tf: str) -> pd.DataFrame:
    df = df.sort_values("ts").drop_duplicates("ts").reset_index(drop=True).copy()
    pc = df.close.shift(1)
    tr = pd.concat([df.high - df.low, (df.high - pc).abs(), (df.low - pc).abs()], axis=1).max(axis=1)
    df["atr"] = wilder(tr, 14)
    df["atr_prev"] = df.atr.shift(1)
    d = df.close.diff()
    up, dn = wilder(d.clip(lower=0), 14), wilder((-d).clip(lower=0), 14)
    df["rsi"] = 100 - 100 / (1 + up / dn.replace(0, np.nan))
    df["ema20"], df["ema50"] = ema(df.close, 20), ema(df.close, 50)
    df["sma200"] = df.close.rolling(200).mean()
    df["vr"] = df.volume / df.volume.rolling(20).mean().shift(1)
    rng = (df.high - df.low).replace(0, np.nan)
    df["cpos"] = ((df.close - df.low) / rng).fillna(0.5)
    df["rng_atr"] = (df.high - df.low) / df.atr_prev
    df["cts"] = df.ts + TF_MS[tf]               # close time = when the bar is known
    return df


@dataclass
class Coin:
    name: str
    f: dict[str, pd.DataFrame]
    fund_ts: np.ndarray
    fund_rate: np.ndarray
    hour_cum: np.ndarray        # cumulative hourly funding (rate/8 per hour), indexed by hour number
    hour0: int

    def last_closed(self, tf: str, t: np.ndarray) -> np.ndarray:
        """Index of the last bar of tf closed at or before each t (-1 if none)."""
        return np.searchsorted(self.f[tf].cts.to_numpy(), t, side="right") - 1

    def funding_between(self, a_ms: int, b_ms: int) -> float:
        i = min(max((a_ms // H1) - self.hour0, 0), len(self.hour_cum) - 1)
        j = min(max((b_ms // H1) - self.hour0, 0), len(self.hour_cum) - 1)
        return float(self.hour_cum[j] - self.hour_cum[i])


def load_coin(root: Path, name: str) -> Coin:
    h = root / "data" / "history"
    f = {tf: enrich(pd.read_parquet(h / f"binanceusdm_{name}USDT_USDT_{tf}.parquet"), tf) for tf in TF_MS}
    fd = pd.read_parquet(h / f"binanceusdm_{name}USDT_USDT_funding.parquet").sort_values("ts")
    hours = np.arange(fd.ts.iloc[0] // H1, f["15m"].ts.iloc[-1] // H1 + 2)
    idx = np.searchsorted(fd.ts.to_numpy() // H1, hours, side="right") - 1
    hourly = fd.rate.to_numpy()[np.clip(idx, 0, None)] / 8
    return Coin(name, f, fd.ts.to_numpy(), fd.rate.to_numpy(), np.concatenate([[0], np.cumsum(hourly)])[:-1],
                int(hours[0]))


# ------------------------------------------------------------------------------- trend filter
def htf_dir(c: Coin, t: np.ndarray) -> np.ndarray:
    """+1 long allowed / -1 short allowed / 0 neither: 4h EMA20 vs EMA50 and daily close vs SMA200."""
    h4, d1 = c.f["4h"], c.f["1d"]
    i, j = c.last_closed("4h", t), c.last_closed("1d", t)
    ok = (i >= 0) & (j >= 0)
    i, j = np.clip(i, 0, None), np.clip(j, 0, None)
    up4 = h4.ema20.to_numpy()[i] > h4.ema50.to_numpy()[i]
    dn4 = h4.ema20.to_numpy()[i] < h4.ema50.to_numpy()[i]
    sma = d1.sma200.to_numpy()[j]
    cl = d1.close.to_numpy()[j]
    out = np.where(up4 & (cl > sma), 1, np.where(dn4 & (cl < sma), -1, 0))
    return np.where(ok & ~np.isnan(sma), out, 0)


# ------------------------------------------------------------------------------------ setups
def _sig(df, mask, side, stop, hold=24) -> pd.DataFrame:
    m = mask.fillna(False).to_numpy(bool)
    return pd.DataFrame({"t": df.cts.to_numpy()[m], "side": side, "stop": np.asarray(stop)[m],
                         "ref": df.close.to_numpy()[m], "hold": hold})


def _cat(*parts) -> pd.DataFrame:
    return pd.concat(parts, ignore_index=True).sort_values("t").reset_index(drop=True)


def s_flush(c, K):
    m = c.f["15m"]
    big = (m.rng_atr > K) & (m.vr > 3)
    return _cat(_sig(m, big & (m.close < m.open) & (m.cpos > 0.4), 1, m.low - 0.5 * m.atr),
                _sig(m, big & (m.close > m.open) & (m.cpos < 0.6), -1, m.high + 0.5 * m.atr))


def s_failed_break(c, N):
    h = c.f["1h"]
    ll, hh = h.low.rolling(N).min().shift(1), h.high.rolling(N).max().shift(1)
    return _cat(_sig(h, (h.low < ll) & (h.close > ll) & (h.cpos > 0.6) & (h.vr > 1.2), 1, h.low - 0.25 * h.atr),
                _sig(h, (h.high > hh) & (h.close < hh) & (h.cpos < 0.4) & (h.vr > 1.2), -1, h.high + 0.25 * h.atr))


def s_pd_sweep(c, C):
    h, d = c.f["1h"], c.f["1d"]
    day = h.ts // D1
    dl = pd.Series(d.low.to_numpy(), index=d.ts // D1)
    dh = pd.Series(d.high.to_numpy(), index=d.ts // D1)
    pdl, pdh = (day - 1).map(dl), (day - 1).map(dh)
    out = _cat(_sig(h, (h.low < pdl) & (h.close > pdl) & (h.cpos > C), 1, h.low - 0.25 * h.atr),
               _sig(h, (h.high > pdh) & (h.close < pdh) & (h.cpos < 1 - C), -1, h.high + 0.25 * h.atr))
    out["day"] = (out.t - H1) // D1
    return out.groupby(["day", "side"]).head(1).drop(columns="day").sort_values("t").reset_index(drop=True)


def s_donchian4h(c, N):
    q = c.f["4h"]
    hh, ll = q.high.rolling(N).max().shift(1), q.low.rolling(N).min().shift(1)
    return _cat(_sig(q, q.close > hh, 1, q.close - 2 * q.atr, 72), _sig(q, q.close < ll, -1, q.close + 2 * q.atr, 72))


def s_ema_pullback(c, R):
    h = c.f["1h"]
    i = np.clip(c.last_closed("4h", h.cts.to_numpy()), 0, None)
    q = c.f["4h"]
    up = (q.ema20.to_numpy()[i] > q.ema50.to_numpy()[i]) & (q.close.to_numpy()[i] > q.ema20.to_numpy()[i])
    dn = (q.ema20.to_numpy()[i] < q.ema50.to_numpy()[i]) & (q.close.to_numpy()[i] < q.ema20.to_numpy()[i])
    touch_lo = (h.low <= h.ema20).astype(int).rolling(3).max() > 0
    touch_hi = (h.high >= h.ema20).astype(int).rolling(3).max() > 0
    pc = h.close.shift(1)
    lo3, hi3 = h.low.rolling(3).min(), h.high.rolling(3).max()
    lg = pd.Series(up, index=h.index) & touch_lo & (h.close > h.ema20) & (h.close > pc) & h.rsi.between(40, R)
    sh = pd.Series(dn, index=h.index) & touch_hi & (h.close < h.ema20) & (h.close < pc) & h.rsi.between(100 - R, 60)
    return _cat(_sig(h, lg, 1, lo3 - 0.25 * h.atr), _sig(h, sh, -1, hi3 + 0.25 * h.atr))


def s_squeeze(c, N):
    h = c.f["1h"]
    mid, sd = h.close.rolling(20).mean(), h.close.rolling(20).std()
    inside = ((mid + 2 * sd) < (h.ema20 + 1.5 * h.atr)) & ((mid - 2 * sd) > (h.ema20 - 1.5 * h.atr))
    streak = inside.astype(int).groupby((~inside).cumsum()).cumsum()
    ready = streak.shift(1) >= N
    return _cat(_sig(h, ready & (h.close > mid + 2 * sd), 1, np.minimum(mid, h.close - 0.5 * h.atr)),
                _sig(h, ready & (h.close < mid - 2 * sd), -1, np.maximum(mid, h.close + 0.5 * h.atr)))


def s_orb(c, S):
    m = c.f["15m"]
    open_min = {"london": 7 * 60, "ny": 13 * 60 + 30}[S]
    mod = (m.ts % D1) // 60_000
    day = m.ts // D1
    in_or = (mod >= open_min) & (mod < open_min + 60)
    rng = m[in_or].groupby(day[in_or]).agg(hi=("high", "max"), lo=("low", "min"), n=("high", "size"))
    rng = rng[rng.n == 4]
    win = (mod >= open_min + 60) & (mod < open_min + 300)
    w = m[win].assign(day=day[win])
    w = w.join(rng, on="day", how="inner")
    brk = w[((w.close > w.hi) | (w.close < w.lo)) & (w.vr > 1.2)].groupby("day").head(1)
    side = np.where(brk.close > brk.hi, 1, -1)
    return pd.DataFrame({"t": brk.cts.to_numpy(), "side": side, "stop": ((brk.hi + brk.lo) / 2).to_numpy(),
                         "ref": brk.close.to_numpy(), "hold": 24}).sort_values("t").reset_index(drop=True)


def s_vwap_fade(c, K):
    m, h = c.f["15m"], c.f["1h"]
    day = m.ts // D1
    tp = (m.high + m.low + m.close) / 3
    vw = (tp * m.volume).groupby(day).cumsum() / m.volume.groupby(day).cumsum()
    vmap = pd.Series(vw.to_numpy(), index=m.cts.to_numpy())
    v = pd.Series(h.cts.map(vmap).to_numpy(), index=h.index)
    z = (h.close - v) / h.atr
    return _cat(_sig(h, (z < -K) & (h.rsi < 30), 1, h.low - 0.5 * h.atr, 12),
                _sig(h, (z > K) & (h.rsi > 70), -1, h.high + 0.5 * h.atr, 12))


def s_funding(c, P):
    h = c.f["1h"]
    fr = pd.Series(c.fund_rate)
    hiq, loq = fr.rolling(270, min_periods=90).quantile(P / 100), fr.rolling(270, min_periods=90).quantile(1 - P / 100)
    k = np.searchsorted(c.fund_ts, h.ts.to_numpy() + H1, side="right") - 1      # settled by the bar close
    ok = k >= 0
    k = np.clip(k, 0, None)
    f_now, f_hi, f_lo = c.fund_rate[k], hiq.to_numpy()[k], loq.to_numpy()[k]
    hot = pd.Series(ok & (f_now >= f_hi) & (f_now > 0), index=h.index)
    cold = pd.Series(ok & (f_now <= f_lo) & (f_now < 0), index=h.index)
    top = h.high >= h.high.rolling(24).max()
    bot = h.low <= h.low.rolling(24).min()
    return _cat(_sig(h, cold & bot & (h.close > h.open) & (h.cpos > 0.6), 1, h.low - 0.25 * h.atr),
                _sig(h, hot & top & (h.close < h.open) & (h.cpos < 0.4), -1, h.high + 0.25 * h.atr))


def s_btc_lead(c, K, btc: Coin | None = None):
    if btc is None or c.name == "BTC":
        return pd.DataFrame(columns=["t", "side", "stop", "ref", "hold"])
    h = c.f["1h"]
    b = btc.f["1h"].set_index("ts")
    bret = (b.close / b.open - 1).reindex(h.ts).to_numpy()
    batr = (b.atr_prev / b.close.shift(1)).reindex(h.ts).to_numpy()
    aret = (h.close / h.open - 1).to_numpy()
    z = bret / batr
    lg = pd.Series((z > K) & (aret < 0.5 * bret), index=h.index)
    sh = pd.Series((z < -K) & (aret > 0.5 * bret), index=h.index)
    return _cat(_sig(h, lg, 1, h.close - 1.5 * h.atr), _sig(h, sh, -1, h.close + 1.5 * h.atr))


def s_weekend(c, vol_on):
    h = c.f["1h"]
    day = h.ts // D1
    wd = (day + 3) % 7                                   # 1970-01-01 was a Thursday; Monday = 0
    monday = (day - wd) * D1                             # Monday 00:00 UTC of the bar's week, in ms
    wk = h[wd >= 5].groupby(monday[wd >= 5] + 7 * D1).agg(hi=("high", "max"), lo=("low", "min"), n=("high", "size"))
    wk = wk[wk.n >= 40]
    mon = h[wd == 0].assign(week=monday[wd == 0])
    mon = mon.join(wk, on="week", how="inner")
    cond = (mon.close > mon.hi) | (mon.close < mon.lo)
    if vol_on:
        cond &= mon.vr > 1.2
    brk = mon[cond].groupby("week").head(1)
    side = np.where(brk.close > brk.hi, 1, -1)
    mid = ((brk.hi + brk.lo) / 2).to_numpy()
    cl, at = brk.close.to_numpy(), brk.atr.to_numpy()
    stop = np.where(np.abs(cl - mid) > 3 * at, cl - side * 3 * at, mid)
    return pd.DataFrame({"t": brk.cts.to_numpy(), "side": side, "stop": stop, "ref": cl, "hold": 24})


def s_rsi_div(c, L):
    h = c.f["1h"]
    lo, hi, rsi, cl, op, atr = (h[k].to_numpy() for k in ("low", "high", "rsi", "close", "open", "atr"))
    n = len(h)
    rows = []
    for i in range(25, n):
        if lo[i] <= lo[i - 19:i + 1].min() and cl[i] > op[i] and rsi[i] < L:
            j = i - 20 + int(np.argmin(lo[i - 20:i - 4]))
            if lo[i] < lo[j] and rsi[i] > rsi[j] + 3:
                rows.append((h.cts.iat[i], 1, lo[i] - 0.25 * atr[i], cl[i], 24))
        if hi[i] >= hi[i - 19:i + 1].max() and cl[i] < op[i] and rsi[i] > 100 - L:
            j = i - 20 + int(np.argmax(hi[i - 20:i - 4]))
            if hi[i] > hi[j] and rsi[i] < rsi[j] - 3:
                rows.append((h.cts.iat[i], -1, hi[i] + 0.25 * atr[i], cl[i], 24))
    return pd.DataFrame(rows, columns=["t", "side", "stop", "ref", "hold"])


def s_cascade(c, K):
    m = c.f["15m"]
    big = (m.rng_atr > K) & (m.vr > 3)
    mid = (m.high + m.low) / 2
    return _cat(_sig(m, big & (m.close > m.open) & (m.cpos > 0.8), 1, mid),
                _sig(m, big & (m.close < m.open) & (m.cpos < 0.2), -1, mid))


SETUPS = {   # name: (function, (param a, param b), parameter label)
    "flush_fade": (s_flush, (3, 4), "K"),
    "failed_break": (s_failed_break, (20, 48), "N"),
    "prior_day_sweep": (s_pd_sweep, (0.5, 0.7), "C"),
    "donchian_4h": (s_donchian4h, (20, 55), "N"),
    "ema_pullback_1h": (s_ema_pullback, (60, 70), "R"),
    "squeeze_1h": (s_squeeze, (6, 12), "N"),
    "opening_range": (s_orb, ("london", "ny"), "S"),
    "vwap_fade": (s_vwap_fade, (2, 3), "K"),
    "funding_fade": (s_funding, (95, 99), "P"),
    "btc_leads": (s_btc_lead, (1.5, 2.5), "K"),
    "weekend_break": (s_weekend, (False, True), "vol"),
    "rsi_divergence": (s_rsi_div, (35, 45), "L"),
    "cascade_follow": (s_cascade, (3, 4), "K"),
}


# ------------------------------------------------------------------------------------ engine
def run_trades(c: Coin, sig: pd.DataFrame, entry: str, filt: bool, start: int, end: int,
               maker: float, taker: float, slip: float = SLIP, limit_bars: int = LIMIT_BARS,
               limit_offset_atr15: float = LIMIT_OFFSET_ATR15) -> list[dict]:
    """One position at a time. Returns per-trade records with return per unit notional (net of costs)."""
    if sig.empty:
        return []
    sig = sig[(sig.t >= start) & (sig.t < end)]
    if filt and len(sig):
        d = htf_dir(c, sig.t.to_numpy())
        sig = sig[d == sig.side.to_numpy()]
    m = c.f["15m"]
    ts, o, hi, lo, cl = (m[k].to_numpy() for k in ("ts", "open", "high", "low", "close"))
    atr15 = m.atr.to_numpy()
    m_cts = m.cts.to_numpy()
    h1_atr, h1_cts = c.f["1h"].atr.to_numpy(), c.f["1h"].cts.to_numpy()
    n = len(ts)
    out, busy = [], -1
    for t, side, stop, ref, hold in sig[["t", "side", "stop", "ref", "hold"]].itertuples(index=False):
        if t < busy or not np.isfinite(stop):
            continue
        i0 = int(np.searchsorted(ts, t))
        if i0 >= n - 2:
            break
        k15 = int(np.searchsorted(m_cts, t, side="right")) - 1
        k1 = int(np.searchsorted(h1_cts, t, side="right")) - 1
        if k15 < 0 or k1 < 0:
            continue
        s = int(side)
        if entry == "market":
            px, fee_in, j = o[i0] * (1 + s * slip), taker, i0
        else:
            lp = ref - s * limit_offset_atr15 * atr15[k15]
            j = None
            for q in range(i0, min(i0 + limit_bars, n)):
                if (s == 1 and lo[q] < lp) or (s == -1 and hi[q] > lp):
                    j = q
                    break
            if j is None:
                busy = ts[min(i0 + limit_bars, n - 1)]
                continue
            px, fee_in = lp, maker
        dist = (px - stop) * s
        if dist <= 0:
            busy = ts[j] + M15
            continue
        sf = dist / px                                      # stop distance as a fraction of price
        tp1, trail = px + s * TP1_R * dist, TRAIL_ATR1H * h1_atr[k1]
        cur, best, rem, realised, fees = stop, px, 1.0, 0.0, fee_in
        fill_ts, tp1_ts, exit_px, why = ts[j], None, None, ""
        expire = fill_ts + hold * H1
        k = j
        while k < n:
            if (s == 1 and lo[k] <= cur) or (s == -1 and hi[k] >= cur):
                exit_px = (min(cur, o[k]) if s == 1 else max(cur, o[k])) * (1 - s * slip)
                fees += rem * taker
                why = "stop"
                break
            if tp1_ts is None and ((s == 1 and hi[k] >= tp1) or (s == -1 and lo[k] <= tp1)):
                p1 = max(tp1, o[k]) if s == 1 else min(tp1, o[k])
                realised += TP1_FRAC * s * (p1 - px) / px
                fees += TP1_FRAC * maker
                rem -= TP1_FRAC
                tp1_ts = ts[k]
                cur = max(cur, px) if s == 1 else min(cur, px)
            if ts[k] + M15 >= expire:
                exit_px = cl[k] * (1 - s * slip)
                fees += rem * taker
                why = "time"
                break
            best = max(best, hi[k]) if s == 1 else min(best, lo[k])
            cur = max(cur, best - trail) if s == 1 else min(cur, best + trail)
            k += 1
        if exit_px is None:
            break
        exit_ts = ts[k] + M15
        realised += rem * s * (exit_px - px) / px
        if tp1_ts is None:
            fund = s * c.funding_between(fill_ts, exit_ts)
        else:
            fund = s * (c.funding_between(fill_ts, tp1_ts) + (1 - TP1_FRAC) * c.funding_between(tp1_ts, exit_ts))
        out.append({"t": int(t), "fill_ts": int(fill_ts), "exit_ts": int(exit_ts), "side": s, "sf": sf,
                    "gross": realised, "fees": fees, "funding": fund, "net": realised - fees - fund, "why": why})
        busy = exit_ts
    return out


def r_of(tr: pd.DataFrame, risk=RISK, cap=CAP) -> pd.Series:
    """Trade result in R (multiples of the planned risk), after costs, with the leverage cap applied."""
    return np.minimum(risk / tr.sf, cap) * tr.net / risk


def metrics(tr: pd.DataFrame, weeks: float) -> dict:
    if tr.empty:
        return {"trades": 0}
    r = r_of(tr)
    gross_r = np.minimum(RISK / tr.sf, CAP) * tr.gross / RISK
    fee_r = np.minimum(RISK / tr.sf, CAP) * (tr.fees + tr.funding) / RISK
    eq = np.cumprod(1 + RISK * r.to_numpy())
    dd = float((eq / np.maximum.accumulate(eq) - 1).min())
    pos, neg = r[r > 0].sum(), -r[r < 0].sum()
    sd = r.std(ddof=1) if len(r) > 1 else np.nan
    return {"trades": len(r), "per_week": round(len(r) / weeks, 2), "win_rate": round(100 * (r > 0).mean(), 1),
            "avg_R": round(r.mean(), 3), "pf": round(pos / neg, 2) if neg > 0 else np.inf,
            "t_stat": round(r.mean() / sd * math.sqrt(len(r)), 2) if sd and sd > 0 else 0.0,
            "return_pct": round(100 * (eq[-1] - 1), 1), "max_dd_pct": round(100 * dd, 1),
            "fees_pct_of_gross_wins": round(100 * fee_r.sum() / gross_r[gross_r > 0].sum(), 1)
            if (gross_r > 0).any() else np.nan}


# ---------------------------------------------------------------------------------- portfolio
def portfolio(trades: pd.DataFrame, risk: float, cap: float, kill: float, max_pos=2, day_stop=0.03,
              one_per_coin: bool = False) -> dict:
    tr = trades.sort_values("fill_ts").reset_index(drop=True)
    eq, peak, open_, curve, taken = 1.0, 1.0, [], [], 0
    day, day_start, halted = None, 1.0, False
    for row in tr.itertuples(index=False):
        still = []
        for (x_ts, pnl, coin) in open_:
            if x_ts <= row.fill_ts:
                eq += pnl
                peak = max(peak, eq)
                curve.append((x_ts, eq))
            else:
                still.append((x_ts, pnl, coin))
        open_ = still
        if eq < peak * (1 - kill):
            halted = True
        if halted:
            break
        d = row.fill_ts // D1
        if d != day:
            day, day_start = d, eq
        if len(open_) >= max_pos or eq < day_start * (1 - day_stop):
            continue
        coin = getattr(row, "coin", "")
        if one_per_coin and any(c == coin for _, _, c in open_):
            continue
        notional = min(risk / row.sf, cap) * eq
        open_.append((row.exit_ts, notional * row.net, coin))
        taken += 1
    for x_ts, pnl, _ in sorted(open_):
        eq += pnl
        curve.append((x_ts, eq))
    c = pd.Series([e for _, e in curve], index=pd.to_datetime([x for x, _ in curve], unit="ms", utc=True))
    dd = float((c / c.cummax() - 1).min()) if len(c) else 0.0
    return {"trades": taken, "return_pct": round(100 * (eq - 1), 1), "max_dd_pct": round(100 * dd, 1),
            "kill_switch": halted, "curve": c}


# ---------------------------------------------------------------------------------------- run
def main(root: Path | None = None) -> Path:
    from .config import load_config
    cfg = load_config()
    root = root or cfg.root
    maker, taker = cfg.sim["maker_fee"], cfg.sim["taker_fee"]
    out = root / "docs" / "backtests" / "setup-lab-2026-12-08"
    out.mkdir(parents=True, exist_ok=True)
    coins = {n: load_coin(root, n) for n in COINS}
    is_lo, is_hi, oos_hi = ms(IS_START), ms(IS_END), ms(OOS_END)
    rows, all_tr = [], []
    for cn, c in coins.items():
        warm = int(c.f["1d"].cts.iloc[200])                 # 200 daily bars for the trend filter
        lo = max(is_lo, warm)
        for name, (fn, params, plabel) in SETUPS.items():
            for p in params:
                sig = fn(c, p, coins["BTC"]) if name == "btc_leads" else fn(c, p)
                if sig is None or sig.empty:
                    continue
                for filt, entry in itertools.product((True, False), ("limit", "market")):
                    tr = pd.DataFrame(run_trades(c, sig, entry, filt, lo, oos_hi, maker, taker))
                    if tr.empty:
                        continue
                    tr["coin"], tr["setup"], tr["param"], tr["filter"], tr["entry"] = cn, name, str(p), filt, entry
                    tr["year"] = pd.to_datetime(tr.fill_ts, unit="ms", utc=True).dt.year
                    tr["sample"] = np.where(tr.fill_ts < is_hi, "IS", "OOS")
                    all_tr.append(tr)
                    for smp, a, b in (("IS", lo, is_hi), ("OOS", is_hi, oos_hi)):
                        sub = tr[tr["sample"] == smp]
                        rows.append({"coin": cn, "setup": name, "param": f"{plabel}={p}", "filter": filt, "entry": entry,
                                     "sample": smp, **metrics(sub, (b - a) / (7 * D1)),
                                     **({f"R_{y}": round(r_of(sub[sub.year == y]).sum(), 1) for y in OOS_YEARS}
                                        if smp == "OOS" else {})})
            print(cn, name, "done", flush=True)
    grid = pd.DataFrame(rows)
    trades = pd.concat(all_tr, ignore_index=True)
    grid.to_csv(out / "grid.csv", index=False)
    trades.to_csv(out / "trades.csv.gz", index=False, compression="gzip")
    n_variants = grid[["coin", "setup", "param", "filter", "entry"]].drop_duplicates().shape[0]
    picks = select(grid)
    picks.to_csv(out / "picks.csv", index=False)
    wf = walk_forward(trades, picks)
    port = portfolio_section(trades, picks)
    write_report(out, grid, picks, wf, port, n_variants)
    return out


def select(grid: pd.DataFrame) -> pd.DataFrame:
    key = ["coin", "setup", "param", "filter", "entry"]
    is_ = grid[(grid["sample"] == "IS") & (grid.trades >= 30)]
    oos = grid[grid["sample"] == "OOS"].set_index(key)
    best = is_.sort_values("avg_R", ascending=False).groupby(["coin", "setup"]).head(1)
    rows = []
    for r in best.itertuples(index=False):
        k = (r.coin, r.setup, r.param, r.filter, r.entry)
        o = oos.loc[k] if k in oos.index else None
        yrs = [o[f"R_{y}"] for y in OOS_YEARS] if o is not None else [np.nan] * 3
        ok = (o is not None and r.avg_R > 0 and r.pf > 1.05 and o.trades >= 30 and o.pf >= 1.15
              and o.avg_R >= 0.05 and o.t_stat >= 2.0 and sum(v > 0 for v in yrs) >= 2)
        rows.append({"coin": r.coin, "setup": r.setup, "variant": f"{r.param} {'trend-filter' if r.filter else 'no-filter'} {r.entry}",
                     "param": r.param, "filter": r.filter, "entry": r.entry,
                     "IS_trades": r.trades, "IS_avg_R": r.avg_R, "IS_pf": r.pf,
                     **{f"OOS_{m}": (o[m] if o is not None else np.nan) for m in
                        ("trades", "per_week", "win_rate", "avg_R", "pf", "t_stat", "return_pct", "max_dd_pct",
                         "fees_pct_of_gross_wins")},
                     **{f"OOS_R_{y}": v for y, v in zip(OOS_YEARS, yrs)}, "PASS": bool(ok)})
    return pd.DataFrame(rows).sort_values(["PASS", "OOS_avg_R"], ascending=[False, False]).reset_index(drop=True)


def walk_forward(trades: pd.DataFrame, picks: pd.DataFrame) -> pd.DataFrame:
    trades = trades.assign(R=r_of(trades))
    out = []
    focus = picks[picks.PASS] if picks.PASS.any() else picks.head(3)
    for p in focus.itertuples(index=False):
        t = trades[(trades.coin == p.coin) & (trades.setup == p.setup)]
        years = sorted(t.year.unique())
        for i, y in enumerate(years[1:], start=1):
            past = t[t.year.isin(years[:i])]
            g = past.groupby(["param", "filter", "entry"]).R.agg(["mean", "size"])
            g = g[g["size"] >= 20]
            if g.empty:
                continue
            pk = g["mean"].idxmax()
            cur = t[(t.year == y) & (t.param == pk[0]) & (t["filter"] == pk[1]) & (t.entry == pk[2])]
            out.append({"coin": p.coin, "setup": p.setup, "year": y, "picked": f"{pk[0]} filter={pk[1]} {pk[2]}",
                        "trades": len(cur), "sum_R": round(cur.R.sum(), 1), "avg_R": round(cur.R.mean(), 3) if len(cur) else np.nan})
    return pd.DataFrame(out)


def portfolio_section(trades: pd.DataFrame, picks: pd.DataFrame) -> dict:
    chosen = picks[picks.PASS]
    label = "passing setups"
    if len(chosen) < 2:
        chosen = picks[(picks.OOS_trades >= 30)].sort_values("OOS_avg_R", ascending=False).head(3)
        label = "NOT passing: the best 3 by out-of-sample R, for illustration only"
    sel = pd.concat([pick_trades(trades, p) for p in chosen.itertuples()])
    res = run_portfolios(sel)
    # post-hoc (NOT pre-registered, labelled as such): the one family that was positive on every coin both
    # in- and out-of-sample, pooled across coins
    don = picks[picks.setup == "donchian_4h"]
    dsel = pd.concat([pick_trades(trades, p) for p in don.itertuples()])
    pooled = {smp: metrics(dsel[dsel["sample"] == smp], 1.0) for smp in ("IS", "OOS")}
    return {"label": label, "members": chosen[["coin", "setup", "variant"]].to_dict("records"), "results": res,
            "donchian": {"members": don[["coin", "setup", "variant"]].to_dict("records"),
                         "pooled": pooled, "results": run_portfolios(dsel)},
            "share_positive_oos": float((grid_oos_avg(trades) > 0).mean())}


def pick_trades(trades: pd.DataFrame, p) -> pd.DataFrame:
    raw = p.param.split("=", 1)[1]
    return trades[(trades.coin == p.coin) & (trades.setup == p.setup) & (trades.param == raw)
                  & (trades["filter"] == p.filter) & (trades.entry == p.entry)]


def grid_oos_avg(trades: pd.DataFrame) -> pd.Series:
    o = trades[trades["sample"] == "OOS"].assign(R=lambda d: r_of(d))
    return o.groupby(["coin", "setup", "param", "filter", "entry"]).R.mean()


def run_portfolios(sel: pd.DataFrame) -> dict:
    res = {}
    for smp in ("IS", "OOS"):
        s = sel[sel["sample"] == smp]
        for nm, risk, cap, kill in (("1% / 5x", 0.01, 5, 0.15), ("3% / 10x", 0.03, 10, 0.35)):
            r = portfolio(s, risk, cap, kill)
            res[(smp, nm)] = {k: v for k, v in r.items() if k != "curve"}
    return res


def write_report(out: Path, grid, picks, wf, port, n_variants):
    def tbl(df):
        if not len(df):
            return "(none)"
        def fmt(v):
            return f"{v:.3g}" if isinstance(v, float) and abs(v) < 10 else (f"{v:.1f}" if isinstance(v, float) else str(v))
        head = "| " + " | ".join(map(str, df.columns)) + " |\n|" + "---|" * len(df.columns)
        return head + "".join("\n| " + " | ".join(fmt(v) for v in r) + " |" for r in df.itertuples(index=False))
    cols = ["coin", "setup", "variant", "IS_trades", "IS_avg_R", "IS_pf", "OOS_trades", "OOS_per_week", "OOS_win_rate",
            "OOS_avg_R", "OOS_pf", "OOS_t_stat", "OOS_return_pct", "OOS_max_dd_pct", "OOS_fees_pct_of_gross_wins",
            "OOS_R_2024", "OOS_R_2025", "OOS_R_2026", "PASS"]
    by_setup = (picks.groupby("setup").agg(coins_pass=("PASS", "sum"), mean_OOS_avg_R=("OOS_avg_R", "mean"),
                                           OOS_trades=("OOS_trades", "sum"))
                .sort_values("mean_OOS_avg_R", ascending=False).reset_index())
    pr = pd.DataFrame([{"sample": k[0], "risk": k[1], **v} for k, v in port["results"].items()])
    d = port["donchian"]
    dpr = pd.DataFrame([{"sample": k[0], "risk": k[1], **v} for k, v in d["results"].items()])
    dpool = pd.DataFrame([{"sample": k, **{kk: vv for kk, vv in v.items() if kk != "per_week"}} for k, v in d["pooled"].items()])
    txt = f"""# Setup lab results (pre-registered 8 Dec 2026)

Rules: see `2026-12-08-setup-lab-preregistration.md` (committed before these results).
In-sample (tuning) {IS_START} to {IS_END}; out-of-sample (verdict) {IS_END} to {OOS_END}.
Binance prices, Hyperliquid fees, 3 bps slippage, funding charged. R = result as a multiple of the 1% risked.
Variants tested: **{n_variants}**. Setup x coin picks judged: **{len(picks)}**; about 1 pass is expected by luck alone.

## Verdict per setup x coin (best in-sample variant, judged out-of-sample)
{tbl(picks[cols])}

## By setup (average over coins of the picked variant's out-of-sample R)
{tbl(by_setup)}

## Walk-forward ({'passing setups' if picks.PASS.any() else 'top 3 by out-of-sample R, none passed'})
{tbl(wf)}

## Portfolio: {port['label']}
Members: {', '.join(f"{m['coin']} {m['setup']} ({m['variant']})" for m in port['members'])}
Max 2 open positions, daily -3% stop on new entries, kill switch -15% (1%) / -35% (3%).
{tbl(pr)}

## Post-hoc look (NOT pre-registered): 4h Donchian pooled across BTC, ETH, SOL
It was the only setup positive on all three coins both in- and out-of-sample, so it is worth a second look,
but choosing it after seeing the results is exactly the kind of selection the pass rules guard against.
Members: {', '.join(f"{m['coin']} ({m['variant']})" for m in d['members'])}
{tbl(dpool)}

As a portfolio (max 2 open, same limits as above):
{tbl(dpr)}

Base rate: {100 * port['share_positive_oos']:.0f}% of all {n_variants} variants had a positive out-of-sample average R.

Full grid: `grid.csv` (every variant, in- and out-of-sample). Trades: `trades.csv.gz`.
"""
    (out / "README.md").write_text(txt)


if __name__ == "__main__":
    print(main())
