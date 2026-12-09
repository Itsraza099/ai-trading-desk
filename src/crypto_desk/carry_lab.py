"""Funding carry (long spot + short perp): the pre-registered paper test of 8 Dec 2026.

Rules: docs/backtests/2026-12-08-expansion-and-carry-preregistration.md (committed before any result).
Run: uv run python -m crypto_desk.carry_lab        (free cached public data, no AI)

Model, per coin, hourly:
  hold q coins spot and short q perp. P/L = q * [(spot_t - spot_0) - (perp_t - perp_0)] (basis)
  + funding received by the short (q * perp_t * rate; negative rates are paid). Income uses Hyperliquid's hourly
  funding where it exists, else Binance's 8h funding credited at its settlement hour. Prices: Binance spot and
  Binance perp 1h closes (Hyperliquid's long price history isn't public; its perp tracks the same index).
  Capital per $1 of hedge = $1 spot + $0.50 perp margin (2x short); returns are on that $1.50.
  The hedge is resized to the capital when it drifts more than 25% (fees paid on both legs), so a rally can't
  quietly add leverage. Decisions once a day at 00:00 UTC on the trailing 7-day average funding, annualised.
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

H1, D1 = 3_600_000, 86_400_000
COINS = ("BTC", "ETH", "SOL", "XRP", "DOGE")
IS_START, IS_END, OOS_END = "2020-07-01", "2024-01-01", "2026-12-07"
SPOT_FEE, PERP_FEE, SLIP = 0.0025, 0.00045, 0.0003
CAPITAL = 1.5
GRID = [(e, x) for e in (0.10, 0.20) for x in (0.0, 0.05)]
HOURS_YEAR = 24 * 365
REBAL = 0.25          # resize the hedge (both legs, fees paid) when it drifts >25% from capital


def ms(s: str) -> int:
    return int(pd.Timestamp(s, tz="UTC").timestamp() * 1000)


def load(root: Path, c: str) -> pd.DataFrame:
    h = root / "data" / "history"
    spot = pd.read_parquet(h / f"binance_{c}USDT_1h.parquet")[["ts", "close"]].rename(columns={"close": "spot"})
    perp = pd.read_parquet(h / f"binanceusdm_{c}USDT_USDT_1h.parquet")[["ts", "close"]].rename(columns={"close": "perp"})
    df = spot.merge(perp, on="ts").sort_values("ts").drop_duplicates("ts")
    df["hour"] = df.ts // H1
    bn = pd.read_parquet(h / f"binanceusdm_{c}USDT_USDT_funding.parquet")
    inc = pd.Series(0.0, index=df.hour)
    b = bn.assign(hour=bn.ts // H1).groupby("hour").rate.sum()
    inc.loc[inc.index.intersection(b.index)] = b.reindex(inc.index.intersection(b.index)).to_numpy()
    df["bn_rate"] = inc.to_numpy()
    df["source"] = "binance"
    hp = h / f"hyperliquid_{c}USDC_USDC_funding.parquet"
    df["hl_rate"] = np.nan
    if hp.exists():
        hl = pd.read_parquet(hp)
        hr = hl.assign(hour=hl.ts // H1).groupby("hour").rate.sum()
        df["hl_rate"] = df.hour.map(hr)
        first = int(hr.index.min())
        on = (df.hour >= first) & df.hl_rate.notna()
        df["rate"] = np.where(on, df.hl_rate.fillna(0), df.bn_rate)
        df.loc[on, "source"] = "hyperliquid"
    else:
        df["rate"] = df.bn_rate
    return df.reset_index(drop=True)


def simulate(df: pd.DataFrame, enter: float | None, exit_: float | None, lo: int, hi: int) -> dict:
    """enter=None -> always on. Returns daily equity on capital and stats."""
    d = df[(df.ts >= lo - 8 * D1) & (df.ts < hi)].reset_index(drop=True)
    sig = d.rate.rolling(24 * 7, min_periods=24 * 7).mean() * HOURS_YEAR      # annualised 7-day average
    eq, pos, q, s0, p0, peak_px = 1.0, False, 0.0, 0.0, 0.0, 0.0
    curve, trades, topups, neg_hours, in_hours, fees, rebalances = [], 0, 0, 0, 0, 0.0, 0
    spot, perp, rate, ts = d.spot.to_numpy(), d.perp.to_numpy(), d.rate.to_numpy(), d.ts.to_numpy()
    sg = sig.to_numpy()
    rt = SPOT_FEE + PERP_FEE + 2 * SLIP           # one side, both legs, as a fraction of notional
    for i in range(1, len(d)):
        if ts[i] < lo:
            continue
        if pos:                                    # hourly P/L on the hedge
            pnl = q * ((spot[i] - spot[i - 1]) - (perp[i] - perp[i - 1])) + q * perp[i] * rate[i]
            eq += pnl / CAPITAL
            in_hours += 1
            neg_hours += rate[i] < 0
            peak_px = max(peak_px, perp[i])
        if ts[i] % D1 == 0:                        # daily decision at 00:00 UTC
            s = sg[i - 1]
            want = True if enter is None else (pos and not (s < exit_)) or (not pos and s > enter)
            if np.isnan(s) and enter is not None:
                want = pos
            if want and pos and abs(q * perp[i] / eq - 1) > REBAL:   # keep the hedge sized to capital
                dq = eq / perp[i] - q
                eq -= abs(dq) * perp[i] * rt / CAPITAL
                q += dq
                rebalances += 1
            if want and not pos:
                n = eq                              # hedge notional = equity (capital = 1.5 x notional / 1.5)
                q = n / perp[i]
                eq -= n * rt / CAPITAL
                fees += n * rt
                pos, s0, p0, peak_px, trades = True, spot[i], perp[i], perp[i], trades + 1
            elif not want and pos:
                n = q * perp[i]
                eq -= n * rt / CAPITAL
                fees += n * rt
                topups += peak_px > 1.4 * p0
                pos = False
            curve.append((ts[i], eq))
    if pos:
        topups += peak_px > 1.4 * p0
    c = pd.Series([e for _, e in curve], index=pd.to_datetime([t for t, _ in curve], unit="ms", utc=True))
    yrs = (hi - lo) / (365.25 * D1)
    dd = float((c / c.cummax() - 1).min()) if len(c) else 0.0
    by_year = c.resample("YE").last().pct_change()
    by_year.iloc[0] = c.resample("YE").last().iloc[0] / 1.0 - 1 if len(by_year) else 0
    return {"annual_pct": round(100 * (c.iloc[-1] ** (1 / yrs) - 1), 1) if len(c) else 0.0,
            "max_dd_pct": round(100 * dd, 1), "entries": trades, "time_in_pct": round(100 * in_hours / max(1, len(c) * 24), 0),
            "neg_funding_hours_pct": round(100 * neg_hours / max(1, in_hours), 0), "topups_needed": int(topups), "rebalances": rebalances,
            "years": {int(k.year): round(100 * v, 1) for k, v in by_year.items()}, "curve": c}


def perp_only(df: pd.DataFrame, lo: int, hi: int) -> dict | None:
    """Short Hyperliquid perp, long Binance perp, on the 7-day funding spread. No price basis (both track index)."""
    d = df[df.source == "hyperliquid"]
    if len(d) < 24 * 60:
        return None
    d = d[(d.ts >= lo) & (d.ts < hi)].reset_index(drop=True)
    spread = (d.hl_rate.fillna(0) - d.bn_rate)
    sig = spread.rolling(24 * 7).mean() * HOURS_YEAR
    eq, pos, curve = 1.0, False, []
    cost = 2 * (0.00045 + 0.0005 + SLIP)
    cap = 1.0                                        # $0.50 margin on each venue per $1 notional
    for i in range(len(d)):
        if pos:
            eq += spread.iat[i] / cap
        if d.ts.iat[i] % D1 == 0 and not np.isnan(sig.iat[i - 1] if i else np.nan):
            s = sig.iat[i - 1]
            if not pos and s > 0.10:
                pos, eq = True, eq - cost / 2 / cap
            elif pos and s < 0.02:
                pos, eq = False, eq - cost / 2 / cap
            curve.append((d.ts.iat[i], eq))
    c = pd.Series([e for _, e in curve], index=pd.to_datetime([t for t, _ in curve], unit="ms", utc=True))
    yrs = (d.ts.iat[-1] - d.ts.iat[0]) / (365.25 * D1)
    return {"from": str(c.index[0].date()), "annual_pct": round(100 * (c.iloc[-1] ** (1 / yrs) - 1), 1),
            "max_dd_pct": round(100 * float((c / c.cummax() - 1).min()), 1)}


def main() -> Path:
    from .config import load_config
    root = load_config().root
    out = root / "docs" / "backtests" / "carry-2026-12-08"
    out.mkdir(parents=True, exist_ok=True)
    rows, picks, perp_rows, fund_rows = [], [], [], []
    for c in COINS:
        df = load(root, c)
        lo = max(ms(IS_START), int(df.ts.iloc[0]) + 8 * D1)
        f = df[df.ts >= ms("2024-01-01")]
        fund_rows.append({"coin": c, "hl_funding_from": str(pd.to_datetime(df[df.source == "hyperliquid"].ts.min(), unit="ms").date())
                          if (df.source == "hyperliquid").any() else "none",
                          "avg_funding_2024_26_pct_yr": round(100 * f.rate.mean() * HOURS_YEAR, 1),
                          "hours_negative_2024_26_pct": round(100 * (f.rate < 0).mean(), 0)})
        variants = [("always on", None, None)] + [(f"enter>{e:.0%} exit<{x:.0%}", e, x) for e, x in GRID]
        res = {}
        for name, e, x in variants:
            for smp, a, b in (("IS", lo, ms(IS_END)), ("OOS", ms(IS_END), ms(OOS_END))):
                r = simulate(df, e, x, a, b)
                res[(name, smp)] = r
                rows.append({"coin": c, "variant": name, "sample": smp,
                             **{k: v for k, v in r.items() if k not in ("curve", "years")},
                             **{f"y{y}": v for y, v in r["years"].items() if smp == "OOS"}})
        best = max((v for v in variants if v[1] is not None), key=lambda v: res[(v[0], "IS")]["annual_pct"])
        o, base = res[(best[0], "OOS")], res[("always on", "OOS")]
        yrs_ok = all(o["years"].get(y, -1) > 0 for y in (2024, 2025, 2026))
        ok = o["annual_pct"] >= 5 and o["max_dd_pct"] > -10 and yrs_ok and o["annual_pct"] > base["annual_pct"]
        picks.append({"coin": c, "picked": best[0], "IS_annual_pct": res[(best[0], "IS")]["annual_pct"],
                      "OOS_annual_pct": o["annual_pct"], "OOS_max_dd_pct": o["max_dd_pct"],
                      "OOS_2024": o["years"].get(2024), "OOS_2025": o["years"].get(2025), "OOS_2026": o["years"].get(2026),
                      "OOS_time_in_pct": o["time_in_pct"], "OOS_entries": o["entries"], "topups_needed": o["topups_needed"],
                      "always_on_OOS_annual_pct": base["annual_pct"], "always_on_OOS_max_dd_pct": base["max_dd_pct"],
                      "CLEARLY_WORKS": bool(ok)})
        po = perp_only(df, ms("2023-01-01"), ms(OOS_END))
        if po:
            perp_rows.append({"coin": c, **po})
        print(c, "done", flush=True)
    grid, pk, pp, fd = pd.DataFrame(rows), pd.DataFrame(picks), pd.DataFrame(perp_rows), pd.DataFrame(fund_rows)
    grid.to_csv(out / "grid.csv", index=False)
    pk.to_csv(out / "picks.csv", index=False)

    def tbl(df):
        if df.empty:
            return "(none)"
        def f(v):
            return "–" if isinstance(v, float) and math.isnan(v) else (f"{v:.3g}" if isinstance(v, float) and abs(v) < 10 else str(v))
        return ("| " + " | ".join(df.columns) + " |\n|" + "---|" * len(df.columns) +
                "".join("\n| " + " | ".join(f(v) for v in r) + " |" for r in df.itertuples(index=False)))
    (out / "README.md").write_text(f"""# Funding carry, long spot + short perp (pre-registered 8 Dec 2026)

Costs: spot 0.25% a side (UK retail exchange), Hyperliquid perp 0.045% a side, 3 bps slippage per leg.
Capital = $1 spot + $0.50 perp margin per $1 hedged; returns are on that capital. Basis risk included
(Binance spot vs perp 1h closes). Income = Hyperliquid hourly funding where it exists, else Binance funding.
Variant picked on 2020-07..2023-12, judged on 2024-01..2026-12.

## Funding backdrop
{tbl(fd)}

## Verdict per coin
"Clearly works" = out-of-sample >= 5% a year on capital, drawdown better than -10%, positive in 2024, 2025 and 2026,
and better than always-on.
{tbl(pk)}

## Perp-only (short Hyperliquid, long Binance on the funding spread): information only, not available to UK retail
{tbl(pp)}

All variants: `grid.csv`.
""")
    return out


if __name__ == "__main__":
    print(main())
