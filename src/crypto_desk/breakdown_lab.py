"""Breakdown / breakout continuation: the pre-registered test of 9 Dec 2026.

Rules: docs/backtests/2026-12-09-breakdown-continuation-preregistration.md (decided before any result).
Run: uv run python -m crypto_desk.breakdown_lab
"""
from __future__ import annotations

import itertools
import math

import numpy as np
import pandas as pd

from . import setup_lab as L

COINS = ("BTC", "ETH", "SOL", "BNB", "DOGE")
CORE = ("BTC", "ETH", "SOL")
SLIP_ALT = 5 / 1e4 + 2 / 1e4
GRID = list(itertools.product((1.5, 2.5), (1.5, 2.5), (6, 24), ("pullback", "market"), (True, False)))
SHOCK = (3.0, 3.0, 24, "pullback", False)


def signals(c: L.Coin, R: float, V: float, hold: int) -> pd.DataFrame:
    h = c.f["1h"]
    ll, hh = h.low.rolling(24).min().shift(1), h.high.rolling(24).max().shift(1)
    big = (h.rng_atr >= R) & (h.vr >= V)
    dn = big & (h.close < ll) & (h.cpos <= 0.3)
    up = big & (h.close > hh) & (h.cpos >= 0.7)
    parts = []
    for mask, side in ((dn, -1), (up, 1)):
        m = mask.fillna(False).to_numpy(bool)
        hi, lo, cl, atr = (h[k].to_numpy()[m] for k in ("high", "low", "close", "atr"))
        stop = hi + 0.25 * atr if side < 0 else lo - 0.25 * atr
        ref = cl + 0.5 * (hi - cl) if side < 0 else cl - 0.5 * (cl - lo)       # 50% pullback into the candle
        parts.append(pd.DataFrame({"t": h.cts.to_numpy()[m], "side": side, "stop": stop, "ref": ref, "hold": hold}))
    return pd.concat(parts, ignore_index=True).sort_values("t").reset_index(drop=True)


def run_variant(c: L.Coin, v: tuple, maker: float, taker: float) -> pd.DataFrame:
    R, V, hold, entry, filt = v
    slip = L.SLIP if c.name in CORE else SLIP_ALT
    kw = dict(limit_bars=24, limit_offset_atr15=0.0) if entry == "pullback" else {}
    tr = pd.DataFrame(L.run_trades(c, signals(c, R, V, hold), "limit" if entry == "pullback" else "market", filt,
                                   L.ms(L.IS_START), L.ms(L.OOS_END), maker, taker, slip, **kw))
    if tr.empty:
        return tr
    tr["coin"] = c.name
    tr["sample"] = np.where(tr.t < L.ms(L.IS_END), "IS", "OOS")
    tr["R"] = L.r_of(tr)
    return tr


def vname(v):
    R, V, hold, entry, filt = v
    return f"R{R} V{V} {hold}h {entry} {'trend' if filt else 'nofilter'}"


def stats(r: pd.Series) -> dict:
    if not len(r):
        return {"trades": 0, "avg_R": np.nan, "pf": np.nan, "t": np.nan}
    pos, neg = r[r > 0].sum(), -r[r < 0].sum()
    sd = r.std(ddof=1) if len(r) > 1 else np.nan
    return {"trades": len(r), "avg_R": round(float(r.mean()), 3), "pf": round(float(pos / neg), 2) if neg > 0 else np.inf,
            "t": round(float(r.mean() / sd * math.sqrt(len(r))), 2) if sd and sd > 0 else 0.0}


def tbl(df: pd.DataFrame) -> str:
    def f(v):
        return "–" if v is None or (isinstance(v, float) and math.isnan(v)) else str(v)
    return ("| " + " | ".join(map(str, df.columns)) + " |\n|" + "---|" * len(df.columns) +
            "".join("\n| " + " | ".join(f(v) for v in r) + " |" for r in df.itertuples(index=False)))


def main():
    from .config import load_config
    cfg = load_config()
    root, maker, taker = cfg.root, cfg.sim["maker_fee"], cfg.sim["taker_fee"]
    out = root / "docs" / "backtests" / "breakdown-2026-12-09"
    out.mkdir(parents=True, exist_ok=True)
    coins = {n: L.load_coin(root, n) for n in COINS}
    rows, trades = [], {}
    for v in GRID + [SHOCK]:
        tr = pd.concat([t for t in (run_variant(c, v, maker, taker) for c in coins.values()) if len(t)],
                       ignore_index=True)
        trades[v] = tr
        for smp in ("IS", "OOS"):
            s = tr[tr["sample"] == smp]
            rows.append({"variant": vname(v), "shock_bucket": v == SHOCK, "sample": smp, **stats(s.R),
                         **{f"{c}_avg_R": round(s[s.coin == c].R.mean(), 3) if (s.coin == c).any() else np.nan
                            for c in COINS}})
        print(vname(v), "done", flush=True)
    grid = pd.DataFrame(rows)
    grid.to_csv(out / "grid.csv", index=False)

    ins = grid[(grid["sample"] == "IS") & ~grid.shock_bucket & (grid.trades >= 150)]
    pick = ins.sort_values("avg_R", ascending=False).iloc[0].variant
    v = next(x for x in GRID if vname(x) == pick)
    tr = trades[v]
    is_, oos = tr[tr["sample"] == "IS"], tr[tr["sample"] == "OOS"]
    so = stats(oos.R)
    coins_pos = sum(1 for c in COINS if (oos.coin == c).any() and oos[oos.coin == c].R.mean() > 0)
    passed = bool(so["avg_R"] > 0 and so["pf"] >= 1.10 and so["trades"] >= 150 and coins_pos >= 3
                  and is_.R.mean() > 0)
    per_coin = pd.DataFrame([{"coin": c, **{f"IS_{k}": x for k, x in stats(is_[is_.coin == c].R).items()},
                              **{f"OOS_{k}": x for k, x in stats(oos[oos.coin == c].R).items()}} for c in COINS])
    weeks = (L.ms(L.OOS_END) - L.ms(L.IS_END)) / (7 * L.D1)
    shock = trades[SHOCK]
    tr.drop(columns=["R"]).to_csv(out / "trades.csv.gz", index=False)

    port = ""
    if passed:
        don = pd.read_csv(root / "docs" / "backtests" / "expansion-2026-12-08" / "trades.csv.gz")
        don = don[don.coin.isin(COINS) & (don["sample"] == "OOS")]
        both = pd.concat([don.assign(src="4h breakout"), oos.drop(columns=["R"]).assign(src="breakdown")])
        yrs = weeks / 52.18
        lines = []
        for name, s in (("4h breakout alone", don), ("breakdown alone", oos), ("both", both)):
            for risk, cap, kill, mp in ((.01, 5, .15, 4), (.03, 10, .35, 4)):
                p = L.portfolio(s, risk, cap, kill, max_pos=mp, one_per_coin=True)
                lines.append({"set": name, "risk": f"{risk:.0%}", "trades_per_week": round(p["trades"] / weeks, 2),
                              "annual_pct": round(100 * ((1 + p["return_pct"] / 100) ** (1 / yrs) - 1), 1),
                              "max_dd_pct": p["max_dd_pct"]})
        dr = both.assign(R=L.r_of(both), day=lambda d: d.exit_ts // L.D1).pivot_table(
            index="day", columns="src", values="R", aggfunc="sum").fillna(0)
        port = (f"\n## Portfolio, 2024-26, 5 coins, max 4 open, 1 per coin\n{tbl(pd.DataFrame(lines))}\n\n"
                f"Correlation of daily R with the 4h breakout: {dr.corr().iloc[0, 1]:.2f}\n")

    (out / "README.md").write_text(f"""# Breakdown / breakout continuation (pre-registered 9 Dec 2026)

Rules: `docs/backtests/2026-12-09-breakdown-continuation-preregistration.md`. 32 variants on BTC, ETH, SOL, BNB,
DOGE; Hyperliquid fees, slippage, funding; one position per coin. Price-only (no dated news history).

Selected on in-sample average R: **{pick}**. Out-of-sample: {so['trades']} trades ({so['trades'] / weeks:.2f}/week),
average {so['avg_R']}R, profit factor {so['pf']}, t = {so['t']}, positive on {coins_pos} of 5 coins.
In-sample: {len(is_)} trades, average {is_.R.mean():.3f}R.

**{"PASS" if passed else "FAIL"}** (needs OOS avg R > 0, PF >= 1.10, >= 150 trades, >= 3 of 5 coins positive, IS > 0).

## Per coin (selected variant)
{tbl(per_coin)}
{port}
## Shock bucket (range >= 3 ATR and volume >= 3x, pullback, 24h, no filter): news proxy, information only
In-sample: {stats(shock[shock['sample'] == 'IS'].R)}. Out-of-sample: {stats(shock[shock['sample'] == 'OOS'].R)}.

## How many variants were positive out-of-sample
{int((grid[(grid['sample'] == 'OOS') & ~grid.shock_bucket].avg_R > 0).sum())} of {len(GRID)}. All variants: `grid.csv`.
""")
    print(out, "PASS" if passed else "FAIL", pick)


if __name__ == "__main__":
    main()
