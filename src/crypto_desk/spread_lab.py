"""Cross-venue perp funding spread (futures only): the pre-registered test of 8 Dec 2026 (addendum).

Rules: docs/backtests/2026-12-08-expansion-and-carry-preregistration.md, "Addendum ... futures only".
Short the perp on the venue paying the higher funding, long the same size on the other; both legs are perps.
Run: uv run python -m crypto_desk.spread_lab
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

H1, D1 = 3_600_000, 86_400_000
COINS = ("BTC", "ETH", "SOL", "XRP", "DOGE")
OTHERS = {"binance": ("binanceusdm", 0.0005), "bybit": ("bybit", 0.00055)}   # OKX: API serves only ~3 months
HL_FEE, SLIP, REBAL, CAPITAL = 0.00045, 0.0003, 0.25, 1.0
GRID = [(e, x) for e in (0.10, 0.20) for x in (0.02, 0.05)]
START, IS_END, OOS_END = "2023-06-01", "2025-01-01", "2026-12-07"
YEAR_H = 24 * 365


def ms(s):
    return int(pd.Timestamp(s, tz="UTC").timestamp() * 1000)


def hourly(path: Path, hours: pd.Index) -> pd.Series:
    """Funding per hour (settlements credited in their hour, 0 elsewhere). NaN before the first record."""
    f = pd.read_parquet(path)
    g = f.assign(h=f.ts // H1).groupby("h").rate.sum()
    s = pd.Series(0.0, index=hours)
    common = s.index.intersection(g.index)
    s.loc[common] = g.loc[common].to_numpy()
    s[s.index < g.index.min()] = np.nan
    return s


def load(root: Path, c: str, other: str) -> pd.DataFrame:
    h = root / "data" / "history"
    hours = pd.RangeIndex(ms(START) // H1, ms(OOS_END) // H1)
    px = pd.read_parquet(h / f"binanceusdm_{c}USDT_USDT_1h.parquet")
    price = pd.Series(px.close.to_numpy(), index=px.ts // H1).reindex(hours).ffill()
    df = pd.DataFrame({"hl": hourly(h / f"hyperliquid_{c}USDC_USDC_funding.parquet", hours),
                       "ot": hourly(h / f"{OTHERS[other][0]}_{c}USDT_USDT_funding.parquet", hours),
                       "price": price.to_numpy()}, index=hours)
    return df.dropna()


def simulate(df: pd.DataFrame, other_fee: float, enter: float, exit_: float, lo: int, hi: int) -> dict:
    d = df[(df.index >= (lo - 8 * D1) // H1) & (df.index < hi // H1)]
    spread = (d.hl - d.ot).to_numpy()                       # >0: Hyperliquid pays more -> short HL, long other
    sig = pd.Series(spread).rolling(24 * 7, min_periods=24 * 7).mean().to_numpy() * YEAR_H
    hrs, price = d.index.to_numpy(), d.price.to_numpy()
    side_cost = HL_FEE + other_fee + 2 * SLIP              # both legs, one side
    eq, pos, q, p0, curve, entries, topups, rebal, worst = 1.0, 0, 0.0, 0.0, [], 0, 0, 0, 0.0
    for i in range(1, len(d)):
        if hrs[i] * H1 < lo:
            continue
        if pos:
            eq += pos * q * price[i] * spread[i] / CAPITAL   # funding difference collected (paid if it flips)
            worst = max(worst, abs(price[i] / p0 - 1))
        if (hrs[i] * H1) % D1 == 0:
            s = sig[i - 1]
            if not np.isnan(s):
                want = pos
                if pos == 0 and abs(s) > enter:
                    want = 1 if s > 0 else -1
                elif pos and (abs(s) < exit_ or np.sign(s) != pos):
                    want = 0
                if want != pos:
                    if pos:
                        eq -= q * price[i] * side_cost / CAPITAL
                        topups += worst > 0.4
                    if want:
                        q, p0, worst = eq / price[i], price[i], 0.0
                        eq -= q * price[i] * side_cost / CAPITAL
                        entries += 1
                    pos = want
                elif pos and abs(q * price[i] / eq - 1) > REBAL:
                    dq = eq / price[i] - q
                    eq -= abs(dq) * price[i] * side_cost / CAPITAL
                    q += dq
                    rebal += 1
            curve.append((hrs[i] * H1, eq))
    c = pd.Series([e for _, e in curve], index=pd.to_datetime([t for t, _ in curve], unit="ms", utc=True))
    yrs = (hi - lo) / (365.25 * D1)
    ye = c.resample("YE").last()
    by_year = ye.pct_change()
    by_year.iloc[0] = ye.iloc[0] - 1
    return {"annual_pct": round(100 * (c.iloc[-1] ** (1 / yrs) - 1), 1), "max_dd_pct": round(100 * float((c / c.cummax() - 1).min()), 1),
            "entries": entries, "time_in_pct": None, "rebalances": rebal, "topups_needed": topups,
            "years": {int(k.year): round(100 * v, 1) for k, v in by_year.items()}}


def main() -> Path:
    from .config import load_config
    root = load_config().root
    out = root / "docs" / "backtests" / "spread-2026-12-08"
    out.mkdir(parents=True, exist_ok=True)
    rows, picks, back = [], [], []
    for c in COINS:
        for other, (_, fee) in OTHERS.items():
            df = load(root, c, other)
            lo = max(ms(START), int(df.index.min()) * H1 + 8 * D1)
            o = df[df.index >= ms(IS_END) // H1]
            back.append({"coin": c, "vs": other, "data_from": str(pd.to_datetime(df.index.min() * H1, unit="ms").date()),
                         "avg_spread_2025_26_pct_yr": round(100 * (o.hl - o.ot).mean() * YEAR_H, 1),
                         "avg_abs_7d_spread_pct_yr": round(100 * (o.hl - o.ot).rolling(168).mean().abs().mean() * YEAR_H, 1)})
            res = {}
            for e, x in GRID:
                for smp, a, b in (("IS", lo, ms(IS_END)), ("OOS", ms(IS_END), ms(OOS_END))):
                    r = simulate(df, fee, e, x, a, b)
                    res[(e, x, smp)] = r
                    rows.append({"coin": c, "vs": other, "enter": e, "exit": x, "sample": smp,
                                 **{k: v for k, v in r.items() if k not in ("years", "time_in_pct")},
                                 **({f"y{y}": v for y, v in r["years"].items()} if smp == "OOS" else {})})
            e, x = max(GRID, key=lambda g: res[(g[0], g[1], "IS")]["annual_pct"])
            o_ = res[(e, x, "OOS")]
            ok = o_["annual_pct"] >= 5 and o_["max_dd_pct"] > -5 and all(o_["years"].get(y, -1) > 0 for y in (2025, 2026))
            picks.append({"coin": c, "vs": other, "picked": f"enter>{e:.0%} exit<{x:.0%}",
                          "IS_annual_pct": res[(e, x, "IS")]["annual_pct"], "OOS_annual_pct": o_["annual_pct"],
                          "OOS_max_dd_pct": o_["max_dd_pct"], "OOS_2025": o_["years"].get(2025), "OOS_2026": o_["years"].get(2026),
                          "OOS_entries": o_["entries"], "topups_needed": o_["topups_needed"], "PASS": bool(ok)})
        print(c, "done", flush=True)
    pd.DataFrame(rows).to_csv(out / "grid.csv", index=False)
    pk, bk = pd.DataFrame(picks), pd.DataFrame(back)
    pk.to_csv(out / "picks.csv", index=False)

    def tbl(df):
        def f(v):
            return "–" if v is None or (isinstance(v, float) and math.isnan(v)) else (f"{v:.3g}" if isinstance(v, float) and abs(v) < 10 else str(v))
        return ("| " + " | ".join(df.columns) + " |\n|" + "---|" * len(df.columns) +
                "".join("\n| " + " | ".join(f(v) for v in r) + " |" for r in df.itertuples(index=False)))
    (out / "README.md").write_text(f"""# Cross-venue perp funding spread, futures only (pre-registered addendum, 8 Dec 2026)

Short the perp on the venue paying more funding, long the same size on the other. Hyperliquid vs Binance and vs
Bybit (OKX's API serves only ~3 months of funding history: untestable). Fees both legs both sides, 3 bps slippage per
leg, $0.50 margin per venue per $1 hedged (returns on $1 capital), legs resized at 25% drift. Not modelled: price
differences between the two venues' perps. Tuned 2023-06..2024-12, judged 2025-01..2026-12.
Pass: >= 5% a year, drawdown better than -5%, positive in 2025 and 2026.

## Funding spread backdrop (2025-2026)
{tbl(bk)}

## Verdict
{tbl(pk)}

UK note: Binance and Bybit derivatives generally aren't available to UK retail users; paper only.
All variants: `grid.csv`.
""")
    return out


if __name__ == "__main__":
    print(main())
