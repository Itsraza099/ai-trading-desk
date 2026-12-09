"""4h breakout on more coins: the pre-registered test of 8 Dec 2026.

Rules: docs/backtests/2026-12-08-expansion-and-carry-preregistration.md (committed before any result).
The live id_donchian4h rule, unchanged, on 10 extra Hyperliquid perps, through the setup_lab engine.
Run: uv run python -m crypto_desk.expansion_lab
"""
from __future__ import annotations

import math
from pathlib import Path

import numpy as np
import pandas as pd

from . import setup_lab as L

CORE = ("BTC", "ETH", "SOL")
EXTRA = ("ZEC", "NEAR", "XRP", "XMR", "AAVE", "ADA", "BNB", "DOGE", "UNI", "LINK")
SLIP_CORE, SLIP_ALT = L.SLIP, 5 / 1e4 + 2 / 1e4
DATA_END_MIN = L.ms("2026-11-01")          # history must reach this, or the coin is untestable


def coin_trades(c: L.Coin, maker: float, taker: float, slip: float) -> pd.DataFrame:
    warm = int(c.f["1d"].cts.iloc[200])
    sig = L.s_donchian4h(c, 55)
    tr = pd.DataFrame(L.run_trades(c, sig, "limit", True, max(L.ms(L.IS_START), warm), L.ms(L.OOS_END),
                                   maker, taker, slip))
    if tr.empty:
        return tr
    tr["coin"] = c.name
    tr["sample"] = np.where(tr.fill_ts < L.ms(L.IS_END), "IS", "OOS")
    tr["year"] = pd.to_datetime(tr.fill_ts, unit="ms", utc=True).dt.year
    return tr


def cagr(ret_pct: float, years: float) -> float:
    return round(100 * ((1 + ret_pct / 100) ** (1 / years) - 1), 1) if years > 0 and ret_pct > -100 else -100.0


def main() -> Path:
    from .config import load_config
    cfg = load_config()
    maker, taker = cfg.sim["maker_fee"], cfg.sim["taker_fee"]
    root = cfg.root
    out = root / "docs" / "backtests" / "expansion-2026-12-08"
    out.mkdir(parents=True, exist_ok=True)
    rows, trades, closes, untestable = [], [], {}, []
    for name in CORE + EXTRA:
        try:
            c = L.load_coin(root, name)
        except FileNotFoundError as e:
            untestable.append(f"{name}: no data ({e.filename})")
            continue
        last = int(c.f["15m"].ts.iloc[-1])
        first_trade_ok = int(c.f["1d"].cts.iloc[200]) < L.ms("2022-07-01")
        if last < DATA_END_MIN or not first_trade_ok:
            untestable.append(f"{name}: history {pd.to_datetime(c.f['1d'].ts.iloc[0], unit='ms').date()} to "
                              f"{pd.to_datetime(last, unit='ms').date()}")
            continue
        tr = coin_trades(c, maker, taker, SLIP_CORE if name in CORE else SLIP_ALT)
        trades.append(tr)
        d = c.f["1d"]
        closes[name] = pd.Series(d.close.to_numpy(), index=pd.to_datetime(d.ts, unit="ms", utc=True))
        row = {"coin": name, "group": "core" if name in CORE else "new"}
        for smp in ("IS", "OOS", "ALL"):
            sub = tr if smp == "ALL" else tr[tr["sample"] == smp]
            lo = int(c.f["1d"].cts.iloc[200]) if smp != "OOS" else L.ms(L.IS_END)
            hi = L.ms(L.IS_END) if smp == "IS" else L.ms(L.OOS_END)
            m = L.metrics(sub, (hi - lo) / (7 * L.D1))
            row.update({f"{smp}_{k}": m.get(k) for k in ("trades", "per_week", "avg_R", "pf", "t_stat", "max_dd_pct")})
        row["PASS"] = bool(row["ALL_trades"] and row["ALL_trades"] >= 60 and (row["IS_avg_R"] or -1) > 0
                           and (row["OOS_avg_R"] or -1) > 0 and (row["ALL_pf"] or 0) >= 1.10)
        rows.append(row)
        print(name, "done", flush=True)
    res = pd.DataFrame(rows)
    allt = pd.concat(trades, ignore_index=True)
    res.to_csv(out / "per_coin.csv", index=False)
    allt.to_csv(out / "trades.csv.gz", index=False, compression="gzip")

    passing = res[(res.group == "new") & res.PASS].coin.tolist()
    members = list(CORE) + passing
    sel = allt[allt.coin.isin(members)]
    port_rows = []
    spans = {"ALL": (sel.fill_ts.min(), L.ms(L.OOS_END)), "OOS": (L.ms(L.IS_END), L.ms(L.OOS_END))}
    for label, coins in (("BTC+ETH+SOL (today)", list(CORE)), ("+ passing new coins", members)):
        s0 = sel[sel.coin.isin(coins)]
        for smp in ("ALL", "OOS"):
            s = s0 if smp == "ALL" else s0[s0["sample"] == "OOS"]
            yrs = (spans[smp][1] - spans[smp][0]) / (365.25 * L.D1)
            for rname, risk, cap, kill, mp, opc in (("1% risk, max 2 open", .01, 5, .15, 2, False),
                                                    ("1% risk, 1 per coin, max 4 open", .01, 5, .15, 4, True),
                                                    ("3% risk, max 2 open", .03, 10, .35, 2, False),
                                                    ("3% risk, 1 per coin, max 3 open", .03, 10, .35, 3, True)):
                p = L.portfolio(s, risk, cap, kill, max_pos=mp, one_per_coin=opc)
                port_rows.append({"coins": label, "period": smp, "rules": rname, "trades": p["trades"],
                                  "per_week": round(p["trades"] / (yrs * 52.18), 2), "return_pct": p["return_pct"],
                                  "annual_pct": cagr(p["return_pct"], yrs), "max_dd_pct": p["max_dd_pct"],
                                  "kill_switch": p["kill_switch"]})
    port = pd.DataFrame(port_rows)
    port.to_csv(out / "portfolio.csv", index=False)

    px = pd.DataFrame(closes)
    oos = px[px.index >= pd.Timestamp(L.IS_END, tz="UTC")].pct_change()
    cm = oos[members].corr()
    avg_corr = float(cm.where(~np.eye(len(cm), dtype=bool)).stack().mean())
    allt["R"] = L.r_of(allt)
    dr = allt[allt.coin.isin(members)].assign(day=lambda d: d.exit_ts // L.D1).pivot_table(
        index="day", columns="coin", values="R", aggfunc="sum").fillna(0)
    rc = dr.corr()
    avg_r_corr = float(rc.where(~np.eye(len(rc), dtype=bool)).stack().mean())
    write(out, res, port, untestable, passing, avg_corr, avg_r_corr)
    return out


def write(out: Path, res, port, untestable, passing, avg_corr, avg_r_corr):
    def tbl(df):
        def f(v):
            if isinstance(v, float):
                return "–" if math.isnan(v) else (f"{v:.3g}" if abs(v) < 10 else f"{v:.1f}")
            return str(v)
        return ("| " + " | ".join(df.columns) + " |\n|" + "---|" * len(df.columns) +
                "".join("\n| " + " | ".join(f(v) for v in r) + " |" for r in df.itertuples(index=False)))
    cols = ["coin", "group", "IS_trades", "IS_avg_R", "IS_pf", "OOS_trades", "OOS_per_week", "OOS_avg_R", "OOS_pf",
            "OOS_t_stat", "OOS_max_dd_pct", "ALL_trades", "ALL_avg_R", "ALL_pf", "PASS"]
    (out / "README.md").write_text(f"""# 4h breakout on more coins (pre-registered 8 Dec 2026)

Rule unchanged from the live id_donchian4h (55-bar 4h breakout, trend filter, limit entry, 72h max hold).
Hyperliquid fees, Binance funding, slippage 3+0.5 bps (BTC/ETH/SOL) or 5+2 bps (new coins).
In-sample = start to 2023-12-31, out-of-sample = 2024-01-01 to 2026-12-07. No tuning per coin.

Pass (pre-registered): >= 60 trades, average R > 0 in both periods, whole-period profit factor >= 1.10.
Passing new coins: **{', '.join(passing) or 'none'}**.
Untestable: {'; '.join(untestable) or 'none'}.

## Per coin
{tbl(res[cols])}

## Portfolio
{tbl(port)}

Average pairwise correlation of daily returns (2024-2026, portfolio coins): {avg_corr:.2f}.
Average pairwise correlation of the setup's daily R across those coins: {avg_r_corr:.2f}.
""")


if __name__ == "__main__":
    print(main())
