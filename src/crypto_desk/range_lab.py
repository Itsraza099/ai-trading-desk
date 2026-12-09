"""Range bounce study, pre-registered 9 Dec 2026: docs/backtests/2026-12-09-range-bounce-preregistration.md.

Buy the floor / sell the ceiling of a confirmed 1h range (several touches of each edge, weak ADX), targets
inside the range, exit as soon as the range breaks. Research only: nothing here touches the live desk.

Run:  uv run python -m crypto_desk.range_lab
"""
from __future__ import annotations

import itertools
import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import setup_lab as L

COINS = ("BTC", "ETH", "SOL", "BNB", "DOGE")
CORE = ("BTC", "ETH", "SOL")
SLIP_CORE, SLIP_ALT = 3 / 1e4 + 0.5 / 1e4, 5 / 1e4 + 2 / 1e4
IS_START, IS_END, OOS_END = L.ms("2020-07-01"), L.ms("2024-01-01"), L.ms("2026-12-07")
ZONE, STOP_ATR, TP2_IN, HOLD_H = 0.25, 0.5, 0.25, 24
W_MIN, W_MAX, TOUCH_TOL, TOUCH_GAP, MIN_TOUCH = 3.0, 10.0, 0.25, 3, 2
GRID = list(itertools.product((24, 48), (20, 25), ("edge", "reject")))
OUT = Path("docs/backtests/range-2026-12-09")


def adx(df: pd.DataFrame, n: int = 14) -> np.ndarray:
    up, dn = df.high.diff(), -df.low.diff()
    pdm = np.where((up > dn) & (up > 0), up, 0.0)
    mdm = np.where((dn > up) & (dn > 0), dn, 0.0)
    pc = df.close.shift(1)
    tr = pd.concat([df.high - df.low, (df.high - pc).abs(), (df.low - pc).abs()], axis=1).max(axis=1)
    atr = L.wilder(tr, n)
    pdi = 100 * L.wilder(pd.Series(pdm, index=df.index), n) / atr
    mdi = 100 * L.wilder(pd.Series(mdm, index=df.index), n) / atr
    dx = 100 * (pdi - mdi).abs() / (pdi + mdi).replace(0, np.nan)
    return L.wilder(dx.fillna(0), n).to_numpy()


def _touches(flags: np.ndarray) -> int:
    n, last = 0, -10
    for i in np.flatnonzero(flags):
        if i - last >= TOUCH_GAP:
            n += 1
        last = i
    return n


def ranges(h1: pd.DataFrame, look: int, adx_max: float) -> pd.DataFrame:
    """For every closed 1h bar k: the range over bars k-look+1..k and whether it is a valid, tradeable range."""
    hi, lo, atr = h1.high.to_numpy(), h1.low.to_numpy(), h1.atr.to_numpy()
    ax = adx(h1)
    top = h1.high.rolling(look).max().to_numpy()
    bot = h1.low.rolling(look).min().to_numpy()
    n = len(h1)
    valid = np.zeros(n, bool)
    for k in range(look, n):
        a = atr[k]
        if not np.isfinite(a) or a <= 0 or not np.isfinite(ax[k]) or ax[k] >= adx_max:
            continue
        w = (top[k] - bot[k]) / a
        if not W_MIN <= w <= W_MAX:
            continue
        s = slice(k - look + 1, k + 1)
        if _touches(hi[s] >= top[k] - TOUCH_TOL * a) >= MIN_TOUCH and _touches(lo[s] <= bot[k] + TOUCH_TOL * a) >= MIN_TOUCH:
            valid[k] = True
    return pd.DataFrame({"cts": h1.cts.to_numpy(), "top": top, "bot": bot, "atr": atr, "valid": valid})


def run(c: L.Coin, look: int, adx_max: float, entry: str, start: int, end: int, maker: float, taker: float,
        slip: float) -> list[dict]:
    m = c.f["15m"]
    ts, o, hi, lo, cl = (m[k].to_numpy() for k in ("ts", "open", "high", "low", "close"))
    a15, cpos = m.atr.to_numpy(), m.cpos.to_numpy()
    rg = ranges(c.f["1h"], look, adx_max)
    kk = np.searchsorted(rg.cts.to_numpy(), ts, side="right") - 1          # last 1h bar closed at each 15m open
    top, bot, ratr, valid = rg.top.to_numpy(), rg.bot.to_numpy(), rg.atr.to_numpy(), rg.valid.to_numpy()
    n = len(ts)
    i = int(np.searchsorted(ts, start))
    stop_i = int(np.searchsorted(ts, end))
    out = []
    while i < min(stop_i, n - 1):
        k = kk[i]
        if k < 0 or not valid[k] or not (bot[k] <= cl[i - 1] <= top[k]):
            i += 1
            continue
        T, B, A = top[k], bot[k], ratr[k]
        fill, side, px = None, 0, 0.0
        if entry == "edge":
            lp, sp = B + ZONE * A, T - ZONE * A
            want_l = cl[i - 1] > lp and lo[i] <= lp
            want_s = cl[i - 1] < sp and hi[i] >= sp
            if want_l and not want_s:
                fill, side, px = i, 1, min(lp, o[i])
            elif want_s and not want_l:
                fill, side, px = i, -1, max(sp, o[i])
        else:
            if lo[i] <= B + ZONE * A and cl[i] > B and cpos[i] >= 0.6:
                side = 1
            elif hi[i] >= T - ZONE * A and cl[i] < T and cpos[i] <= 0.4:
                side = -1
            if side:
                lim = cl[i] - side * L.LIMIT_OFFSET_ATR15 * a15[i]
                for q in range(i + 1, min(i + 1 + L.LIMIT_BARS, n)):
                    if (side == 1 and lo[q] < lim) or (side == -1 and hi[q] > lim):
                        fill, px = q, lim
                        break
                if fill is None:
                    i += 1
                    continue
        if fill is None:
            i += 1
            continue
        stop = B - STOP_ATR * A if side == 1 else T + STOP_ATR * A
        mid, tp2 = (T + B) / 2, (T - TP2_IN * A) if side == 1 else (B + TP2_IN * A)
        if (px - stop) * side <= 0 or (tp2 - px) * side <= 0:
            i = fill + 1
            continue
        sf = (px - stop) * side / px
        cur, rem, realised, fees, tp1_ts, why = stop, 1.0, 0.0, maker, None, ""
        f_ts, expire, j = ts[fill], ts[fill] + HOLD_H * L.H1, fill
        exit_px = None
        while j < n:
            if (side == 1 and lo[j] <= cur) or (side == -1 and hi[j] >= cur):
                exit_px, why = (min(cur, o[j]) if side == 1 else max(cur, o[j])) * (1 - side * slip), "stop" if tp1_ts is None else "breakeven"
                fees += rem * taker
                break
            if tp1_ts is None and ((side == 1 and hi[j] >= mid) or (side == -1 and lo[j] <= mid)) and j > fill:
                p1 = max(mid, o[j]) if side == 1 else min(mid, o[j])
                realised += 0.5 * side * (p1 - px) / px
                fees += 0.5 * maker
                rem, tp1_ts, cur = 0.5, ts[j], px
            if j > fill and ((side == 1 and hi[j] >= tp2) or (side == -1 and lo[j] <= tp2)):
                exit_px, why = (max(tp2, o[j]) if side == 1 else min(tp2, o[j])), "target"
                fees += rem * maker
                break
            if (side == 1 and cl[j] < B) or (side == -1 and cl[j] > T):
                if j + 1 < n:
                    j += 1
                    exit_px, why = o[j] * (1 - side * slip), "range broke"
                    fees += rem * taker
                break
            if ts[j] + L.M15 >= expire:
                exit_px, why = cl[j] * (1 - side * slip), "time"
                fees += rem * taker
                break
            j += 1
        if exit_px is None:
            break
        x_ts = ts[j] + (0 if why == "range broke" else L.M15)
        realised += rem * side * (exit_px - px) / px
        fund = side * (c.funding_between(f_ts, x_ts) if tp1_ts is None else
                       0.5 * c.funding_between(f_ts, tp1_ts) + 0.5 * c.funding_between(f_ts, x_ts))
        out.append({"coin": c.name, "t": int(f_ts), "exit_ts": int(x_ts), "side": side, "entry": px, "stop": stop,
                    "top": T, "bot": B, "sf": sf, "gross": realised, "fees": fees, "funding": fund,
                    "net": realised - fees - fund, "why": why})
        i = j + 1
    return out


def md_table(df: pd.DataFrame, index: bool = False) -> str:
    d = df.reset_index() if index else df
    head = "| " + " | ".join(map(str, d.columns)) + " |\n|" + "---|" * len(d.columns)
    return head + "\n" + "\n".join("| " + " | ".join(str(v) for v in r) + " |" for r in d.itertuples(index=False))


def stats(r: pd.Series) -> dict:
    if len(r) == 0:
        return {"trades": 0, "avg_R": float("nan"), "pf": float("nan"), "t": float("nan"), "win": float("nan")}
    pos, neg = r[r > 0].sum(), -r[r < 0].sum()
    sd = r.std(ddof=1)
    return {"trades": int(len(r)), "avg_R": round(float(r.mean()), 3), "pf": round(float(pos / neg), 2) if neg > 0 else float("inf"),
            "t": round(float(r.mean() / sd * math.sqrt(len(r))), 2) if sd and sd > 0 else 0.0,
            "win": round(float((r > 0).mean()), 3)}


def main() -> Path:
    from .config import load_config
    cfg = load_config()
    maker, taker = cfg.sim["maker_fee"], cfg.sim["taker_fee"]
    root = Path(".")
    coins = {n: L.load_coin(root, n) for n in COINS}
    rows, all_tr = [], {}
    for look, ax, entry in GRID:
        tr = []
        for n, c in coins.items():
            tr += run(c, look, ax, entry, IS_START, OOS_END, maker, taker, SLIP_CORE if n in CORE else SLIP_ALT)
        df = pd.DataFrame(tr)
        df["R"] = L.r_of(df)
        df["oos"] = df.t >= IS_END
        key = f"L{look} ADX<{ax} {entry}"
        all_tr[key] = df
        s_is, s_oos = stats(df[~df.oos].R), stats(df[df.oos].R)
        rows.append({"variant": key, **{f"IS_{k}": v for k, v in s_is.items()}, **{f"OOS_{k}": v for k, v in s_oos.items()}})
        print(key, s_is, s_oos, flush=True)
    grid = pd.DataFrame(rows)
    elig = grid[grid.IS_trades >= 150]
    best = elig.sort_values("IS_avg_R", ascending=False).iloc[0]["variant"] if len(elig) else grid.iloc[0]["variant"]
    df = all_tr[best]
    oos, is_ = df[df.oos], df[~df.oos]
    s_oos, s_is = stats(oos.R), stats(is_.R)
    per = []
    for n in COINS:
        a, b = stats(is_[is_.coin == n].R), stats(oos[oos.coin == n].R)
        per.append({"coin": n, **{f"IS_{k}": v for k, v in a.items()}, **{f"OOS_{k}": v for k, v in b.items()}})
    per = pd.DataFrame(per)
    pos_coins = int((per.OOS_avg_R > 0).sum())
    weeks = (OOS_END - IS_END) / (7 * 86_400_000)
    passed = s_oos["avg_R"] > 0 and s_oos["pf"] >= 1.10 and s_oos["trades"] >= 150 and pos_coins >= 3 and s_is["avg_R"] > 0
    verdict = "PASS" if passed else "MARGINAL" if s_oos["avg_R"] > 0 else "FAIL"
    by_year = oos.assign(y=pd.to_datetime(oos.t, unit="ms").dt.year).groupby("y").R.agg(["count", "mean", "sum"]).round(3)
    why = oos.groupby("why").R.agg(["count", "mean"]).round(3)
    OUT.mkdir(parents=True, exist_ok=True)
    grid.to_csv(OUT / "grid.csv", index=False)
    df.to_csv(OUT / "trades.csv.gz", index=False)
    md = [f"# Range bounce (pre-registered 9 Dec 2026)\n",
          "Rules: `docs/backtests/2026-12-09-range-bounce-preregistration.md`. 8 variants on BTC, ETH, SOL, BNB, DOGE;",
          "Hyperliquid fees, slippage, Binance funding; one position per coin; results in R (1% risk, 5x cap).\n",
          f"Selected on in-sample average R: **{best}**. Out-of-sample 2024-01 … 2026-12-07: {s_oos['trades']} trades "
          f"({s_oos['trades'] / weeks:.1f}/week), average {s_oos['avg_R']:+.3f}R, profit factor {s_oos['pf']}, t = {s_oos['t']}, "
          f"win rate {s_oos['win']:.0%}, positive on {pos_coins} of 5 coins. In-sample: {s_is['trades']} trades, average {s_is['avg_R']:+.3f}R.\n",
          f"**{verdict}** (pass needs OOS avg R > 0, PF ≥ 1.10, ≥ 150 trades, ≥ 3 of 5 coins positive, IS > 0; marginal = OOS avg R > 0 only).\n",
          "## Per coin (selected variant)", md_table(per), "",
          "## Out-of-sample by year", md_table(by_year, True), "",
          "## Out-of-sample by exit reason", md_table(why, True), "",
          "## All 8 variants", md_table(grid), "",
          f"Positive out-of-sample: {int((grid.OOS_avg_R > 0).sum())} of {len(grid)} variants."]
    (OUT / "README.md").write_text("\n".join(md) + "\n")
    print(OUT, verdict, best)
    return OUT


if __name__ == "__main__":
    main()
