"""Backtester: replays history through the SAME scanner, rule planner, risk layer and simulator.

Data and assumptions (stated in every report):
- Prices: Binance USD-M futures candles (free, back to 2019/2020). Hyperliquid's own API only serves
  recent candles, so Binance prices stand in for Hyperliquid prices.
- Fees, contract rules, min order value, maintenance margin: the configured venue (default Hyperliquid).
- Funding: Binance's historical 8h rate, paid hourly at 1/8 per hour (Hyperliquid's convention).
- Decisions at each 1h close (the playbooks are 1h/4h); exits checked on 15m candles. Inside a candle the
  worst case is assumed: stop before target, a limit filled in a candle can be stopped in the same candle,
  trailing stops move only after the candle's stop check.
- Limit entries fill only if price trades THROUGH the limit (touching is not enough): a queue proxy.
- Market entries and stops pay taker fee + slippage; limit entries and targets pay maker fee.
- AI agents are NOT in the loop (that would cost money): this measures the no-AI rules.
"""
from __future__ import annotations

import itertools
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd

from . import history
from .config import Config
from .feed import TF_MS, MarketSpec
from .indicators import FEATURE_COLS, enrich, support_resistance
from .planner import rule_plan
from .risk import RiskManager
from .scanner import Scanner, Setup
from .simulator import Account, PaperExchange

log = logging.getLogger(__name__)
TFS = ("15m", "1h", "4h", "1d")
BAR_MS = TF_MS["15m"]          # exit-check granularity
DECIDE_MS = TF_MS["1h"]        # decision cadence
COOLDOWN_MS = 15 * 60_000
HIST_SOURCE = "binanceusdm"

# Contract rules per venue (Hyperliquid: szDecimals 5/4, max leverage 40/25, MM = half of IM at max lev, $10 min).
VENUE_SPECS = {
    "hyperliquid": {"BTC": MarketSpec("BTC", 0.00001, 1.0, 0.0125, 40, 10.0),
                    "ETH": MarketSpec("ETH", 0.0001, 0.1, 0.02, 25, 10.0),
                    "SOL": MarketSpec("SOL", 0.01, 0.001, 0.025, 20, 10.0)},
    "kucoin": {"BTC": MarketSpec("BTC", 0.001, 0.1, 0.004, 125, 0.0),
               "SOL": MarketSpec("SOL", 1.0, 0.001, 0.01, 50, 0.0),
               "ETH": MarketSpec("ETH", 0.01, 0.01, 0.005, 100, 0.0)},
}


def hist_symbol(sym: str) -> str:
    return sym.split("/")[0] + "/USDT:USDT"


# ---------------------------------------------------------------------------- data
@dataclass
class SymbolData:
    symbol: str                                # venue symbol
    frames: dict[str, pd.DataFrame]
    arrays: dict[str, np.ndarray]
    close_ts: dict[str, np.ndarray]
    bars: pd.DataFrame                         # 15m bars for exits
    funding_ts: np.ndarray
    funding_rate: np.ndarray                   # 8h rates
    levels_cache: dict[int, dict] = field(default_factory=dict)

    def features(self, t_ms: int, half_spread: float, with_levels: bool = False) -> dict | None:
        f: dict = {}
        for tf in TFS:
            i = int(np.searchsorted(self.close_ts[tf], t_ms, side="right")) - 1
            if i < (200 if tf == "1d" else 210):
                return None
            f[tf] = {k: float(v) for k, v in zip(FEATURE_COLS, self.arrays[tf][i]) if not math.isnan(v)}
            if tf == "1h" and with_levels:
                f["levels_1h"] = self._levels(i)
        price = f["15m"]["close"]
        j = int(np.searchsorted(self.funding_ts, t_ms, side="right")) - 1
        fund = float(self.funding_rate[j]) if j >= 0 else None
        f.update(price=price, bid=price * (1 - half_spread), ask=price * (1 + half_spread),
                 spread_bps=2 * half_spread * 1e4, funding_rate=fund, funding_8h=fund, open_interest=None)
        return f

    def _levels(self, i: int) -> dict:
        if i not in self.levels_cache:
            df = self.frames["1h"].iloc[max(0, i - 399): i + 1]
            self.levels_cache = {i: {k: [round(x, 2) for x in v] for k, v in support_resistance(df).items()}}
        return self.levels_cache[i]


def load_symbol(cfg: Config, symbol: str, start_ms: int, end_ms: int) -> SymbolData:
    cache = cfg.root / "data" / "history"
    hs = hist_symbol(symbol)
    warm = 260 * TF_MS["1d"]
    frames, arrays, closes = {}, {}, {}
    for tf in TFS:
        e = enrich(history.candles(HIST_SOURCE, hs, tf, start_ms - warm, end_ms, cache))
        frames[tf] = e
        arrays[tf] = e.reindex(columns=list(FEATURE_COLS)).to_numpy(dtype=float)
        closes[tf] = e["ts"].to_numpy(dtype="int64") + TF_MS[tf]
    fd = history.funding(HIST_SOURCE, hs, start_ms - warm, end_ms, cache)
    return SymbolData(symbol, frames, arrays, closes, frames["15m"][["ts", "open", "high", "low", "close"]],
                      fd["ts"].to_numpy(dtype="int64"), fd["rate"].to_numpy(dtype=float))


def scan_history(data: SymbolData, scanner: Scanner, start_ms: int, end_ms: int, half_spread: float,
                 decide_ms: int = DECIDE_MS) -> list[Setup]:
    out = []
    levels = "mean_reversion" in scanner.enabled
    t = (start_ms // decide_ms + 1) * decide_ms
    while t < end_ms:
        f = data.features(t, half_spread, levels)
        if f is not None:
            for s in scanner.scan_features(f, data.symbol, t):
                if s.playbook != "stand_aside":
                    s.features = {k: f[k] for k in ("price", "bid", "ask", "15m", "1h", "4h", "1d")}
                    out.append(s)
        t += decide_ms
    return out


# ---------------------------------------------------------------------------- simulation
@dataclass
class RunResult:
    name: str
    trades: list[dict]
    equity: pd.Series
    kill_switch_hits: int
    start_balance: float
    months: float
    limits_placed: int = 0
    limits_filled: int = 0

    def metrics(self) -> dict:
        t = pd.DataFrame(self.trades)
        eq = self.equity
        dd = float((eq / eq.cummax() - 1).min()) if len(eq) else 0.0
        end = float(eq.iloc[-1]) if len(eq) else self.start_balance
        m = {"trades": len(t), "trades_per_month": round(len(t) / max(self.months, 1e-9), 1), "win_rate": None,
             "avg_R": None, "profit_factor": None, "return_pct": round((end / self.start_balance - 1) * 100, 1),
             "max_drawdown_pct": round(dd * 100, 1), "fees": 0.0, "funding": 0.0,
             "kill_switch_hits": self.kill_switch_hits,
             "limit_fill_rate": round(self.limits_filled / self.limits_placed * 100, 1) if self.limits_placed else None}
        if len(t):
            wins, losses = t.loc[t.net_pnl > 0, "net_pnl"].sum(), -t.loc[t.net_pnl < 0, "net_pnl"].sum()
            m.update(win_rate=round(float((t["net_pnl"] > 0).mean()) * 100, 1), avg_R=round(float(t["R"].mean()), 3),
                     profit_factor=round(float(wins / losses), 2) if losses > 0 else None,
                     fees=round(float(t["fees"].sum()), 2), funding=round(float(t["funding"].sum()), 2))
        return m


def simulate(name: str, cfg: Config, datas: dict[str, SymbolData], setups: list[Setup], profile: str,
             start_ms: int, end_ms: int, half_spread: float, plan_opts: dict, kill_reset_days: float = 7,
             decide_ms: int = DECIDE_MS, plan_fn=None) -> RunResult:
    s = cfg.sim
    venue_specs = VENUE_SPECS[cfg.venue_name]
    sim = PaperExchange(s["maker_fee"], s["taker_fee"], s["slippage_bps"], range(24))  # funding handled below
    rm = RiskManager(cfg.risk_profile(profile), s["taker_fee"], s["slippage_bps"], s["maker_fee"],
                     s.get("min_notional", 0))
    bal = float(s["starting_balance"])
    acct = Account(name, bal, peak_equity=bal)
    by_time: dict[int, list[Setup]] = {}
    for st in setups:
        if start_ms <= st.ts < end_ms:
            by_time.setdefault(st.ts, []).append(st)
    rows = {}
    for sym, d in datas.items():
        b = d.bars[(d.bars["ts"] >= start_ms) & (d.bars["ts"] < end_ms)]
        rows[sym] = dict(zip(b["ts"].to_numpy(dtype="int64").tolist(), b[["open", "high", "low", "close"]].to_numpy()))
    grid = sorted(set.intersection(*[set(r) for r in rows.values()]))
    trades, eq_pts, kills, halted_at, cooldown = [], [], 0, None, {}
    risk_of: dict[int, float] = {}
    order_risk: dict[int, float] = {}
    prices: dict[str, float] = {}
    placed = filled = 0

    def record(fills):
        for f in fills:
            p = f.position
            trades.append({"symbol": p.symbol, "side": p.side, "playbook": p.playbook, "opened": p.opened_ts,
                           "closed": f.ts, "entry": p.entry, "exit": f.exit_price, "reason": f.reason,
                           "net_pnl": f.net_pnl, "fees": p.entry_fee + f.exit_fee, "funding": p.funding,
                           "R": f.net_pnl / risk_of[p.id] if risk_of.get(p.id) else 0.0})

    for t_open in grid:
        for sym, r in rows.items():
            o, h, l, c = r[t_open]
            prices[sym] = c
            if acct.positions or acct.orders:
                record(sim.on_candle(acct, sym, o, h, l, c, t_open, bar_ms=BAR_MS))
                for od, pos in sim.filled:
                    risk_of[pos.id] = order_risk.pop(od.id, 0.0)
                    filled += 1
                sim.filled.clear()
                sim.cancelled.clear()
                if t_open % 3_600_000 == 0 and acct.positions:
                    d = datas[sym]
                    j = int(np.searchsorted(d.funding_ts, t_open, side="right")) - 1
                    if j >= 0:  # hourly payment at 1/8 of the 8h rate, positions open before the hour
                        rate = float(d.funding_rate[j]) / 8
                        for p in acct.positions:
                            if p.symbol == sym and p.opened_ts < t_open:
                                pay = p.qty * o * rate * p.sign
                                p.funding += pay
                                acct.balance -= pay
        t = t_open + BAR_MS
        if t % decide_ms and not acct.positions:
            continue
        now = datetime.fromtimestamp(t / 1000, timezone.utc)
        eq = acct.equity(prices)
        if acct.halted and halted_at is not None and t - halted_at > kill_reset_days * 86_400_000:
            acct.halted, acct.halt_reason, acct.peak_equity = False, "", eq
        if rm.update_state(acct, eq, now):
            kills += 1
            halted_at = t
            sim.cancel_orders(acct)
            sim.cancelled.clear()
            for sym, p in prices.items():
                record(sim.flatten(acct, sym, p * (1 - half_spread), p * (1 + half_spread), t, "kill_switch"))
        if t % decide_ms:
            continue
        if t % DECIDE_MS == 0:
            eq_pts.append((t, acct.equity(prices)))
        for st in by_time.get(t, []):
            key = (st.symbol, st.playbook, st.direction)
            if t - cooldown.get(key, -COOLDOWN_MS) < COOLDOWN_MS:
                continue
            cooldown[key] = t
            plan = plan_fn(st.to_dict()) if plan_fn else rule_plan(st.to_dict(), plan_opts)
            if plan is None:
                continue
            spec = venue_specs[st.symbol.split("/")[0]]
            f = st.features
            dec = rm.evaluate(plan, acct, acct.equity(prices), f["bid"], f["ask"], spec.contract_size,
                              spec.maintenance_margin, spec.max_leverage, now, (), risk_scale=st.risk_scale)
            if not dec.approved:
                continue
            kw = dict(max_hold_h=plan.max_hold_h, trail_mult=plan.trail_mult, trail_atr=plan.trail_atr,
                      playbook=st.playbook, tp1=plan.tp1, tp1_frac=plan.tp1_frac)
            try:
                if plan.limit_price:
                    od = sim.place_limit(acct, st.symbol, plan.side, dec.qty, dec.leverage, plan.limit_price, plan.stop,
                                         plan.target, spec.maintenance_margin, t, plan.limit_expiry_h, **kw)
                    order_risk[od.id] = dec.risk_usd
                    placed += 1
                else:
                    pos = sim.open(acct, st.symbol, plan.side, dec.qty, dec.leverage, plan.stop, plan.target,
                                   f["bid"], f["ask"], spec.maintenance_margin, t, **kw)
                    risk_of[pos.id] = dec.risk_usd
            except ValueError:
                continue
    sim.cancel_orders(acct)
    for sym, p in prices.items():
        record(sim.flatten(acct, sym, p, p, end_ms, "end_of_test"))
    eq_pts.append((end_ms, acct.balance))
    equity = pd.Series({pd.Timestamp(k, unit="ms", tz="UTC"): v for k, v in eq_pts})
    months = (end_ms - start_ms) / (30.44 * 86_400_000)
    return RunResult(name, trades, equity, kills, bal, months, placed, filled)


def buy_and_hold(data: SymbolData, start_ms: int, end_ms: int, balance: float, taker: float) -> tuple[dict, pd.Series]:
    b = data.bars[(data.bars["ts"] >= start_ms) & (data.bars["ts"] < end_ms)]
    eq = balance * (1 - taker) * b["close"] / float(b["open"].iloc[0])
    dd = float((eq / eq.cummax() - 1).min())
    end = float(eq.iloc[-1] * (1 - taker))
    return ({"return_pct": round((end / balance - 1) * 100, 1), "max_drawdown_pct": round(dd * 100, 1)},
            pd.Series(eq.to_numpy(), index=b.index))


# ---------------------------------------------------------------------------- orchestration
PLAYBOOK_SETS = {"trend_htf": ["trend_htf"], "vol_breakout": ["vol_breakout"], "both": ["trend_htf", "vol_breakout"]}
EXITS = {"fixed_3R": {"exit": "fixed"}, "trail_2atr": {"exit": "trail", "trail_mult": 2.0},
         "trail_3atr": {"exit": "trail", "trail_mult": 3.0}}
ENTRIES = {"market": {"entry": "market"}, "limit": {"entry": "limit", "limit_offset_atr": 0.25, "limit_expiry_h": 3}}


def year_bounds(start_ms: int, end_ms: int) -> list[tuple[str, int, int]]:
    out = []
    y0 = datetime.fromtimestamp(start_ms / 1000, timezone.utc).year
    y1 = datetime.fromtimestamp(end_ms / 1000, timezone.utc).year
    for y in range(y0, y1 + 1):
        lo = max(start_ms, int(datetime(y, 1, 1, tzinfo=timezone.utc).timestamp() * 1000))
        hi = min(end_ms, int(datetime(y + 1, 1, 1, tzinfo=timezone.utc).timestamp() * 1000))
        if hi - lo > 30 * 86_400_000:
            out.append((str(y), lo, hi))
    return out


def run_backtest(cfg: Config, start: str = "2020-07-01", end_ms: int | None = None, out_dir: Path | None = None,
                 profiles=("standard", "aggressive"), entries: tuple | None = None,
                 daily_filters: tuple = (False,)) -> Path:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    end_ms = end_ms or (int(datetime.now(timezone.utc).timestamp() * 1000) // DECIDE_MS) * DECIDE_MS
    start_ms = int(datetime.fromisoformat(start).replace(tzinfo=timezone.utc).timestamp() * 1000)
    half_spread = 0.5 / 1e4
    out_dir = out_dir or cfg.root / "data" / "backtests" / datetime.now(timezone.utc).strftime("%Y%m%d-%H%M")
    out_dir.mkdir(parents=True, exist_ok=True)
    datas = {s: load_symbol(cfg, s, start_ms, end_ms) for s in cfg.symbols}
    setups_by_filter = {}
    for dfl in daily_filters:
        scanner = Scanner({**cfg.scanner, "playbooks": ["trend_htf", "vol_breakout"], "daily_filter": dfl})
        setups_by_filter[dfl] = [s for d in datas.values() for s in scan_history(d, scanner, start_ms, end_ms, half_spread)]
        log.info("daily_filter=%s: %d setups", dfl, len(setups_by_filter[dfl]))
    entry_grid = {k: v for k, v in ENTRIES.items() if entries is None or k in entries}
    years = year_bounds(start_ms, end_ms)
    bal = float(cfg.sim["starting_balance"])

    full_rows, year_rows, curves, all_trades = [], [], {}, []
    for (ps, pbs), (ex, eo), (en, no), profile, dfl in itertools.product(
            PLAYBOOK_SETS.items(), EXITS.items(), entry_grid.items(), profiles, daily_filters):
        sel = [s for s in setups_by_filter[dfl] if s.playbook in pbs]
        opts = {**eo, **no}
        cfg_name = f"{ps}|{ex}|{en}|{profile}" + ("|daily_filter" if dfl else "")
        r = simulate(cfg_name, cfg, datas, sel, profile, start_ms, end_ms, half_spread, opts)
        m = r.metrics()
        full_rows.append({"config": cfg_name, "playbooks": ps, "exit": ex, "entry": en, "profile": profile, **m})
        curves[cfg_name] = r.equity
        all_trades += [{**t, "config": cfg_name} for t in r.trades]
        for y, lo, hi in years:
            ry = simulate(cfg_name, cfg, datas, sel, profile, lo, hi, half_spread, opts)
            year_rows.append({"config": cfg_name, "playbooks": ps, "exit": ex, "entry": en, "profile": profile,
                              "year": y, **ry.metrics()})
        log.info("%s: %s", cfg_name, m)

    btc = next((d for s, d in datas.items() if s.startswith("BTC")), next(iter(datas.values())))
    bh_full, bh_curve = buy_and_hold(btc, start_ms, end_ms, bal, cfg.sim["taker_fee"])
    bh_year = {y: buy_and_hold(btc, lo, hi, bal, cfg.sim["taker_fee"])[0] for y, lo, hi in years}
    regime = {y: ("bull" if v["return_pct"] > 20 else "bear" if v["return_pct"] < -20 else "sideways")
              for y, v in bh_year.items()}

    full = pd.DataFrame(full_rows).sort_values("return_pct", ascending=False)
    yearly = pd.DataFrame(year_rows)
    yearly["regime"] = yearly["year"].map(regime)
    full.to_csv(out_dir / "results_full.csv", index=False)
    yearly.to_csv(out_dir / "results_by_year.csv", index=False)
    tdf = pd.DataFrame(all_trades)
    if len(tdf):
        for c in ("opened", "closed"):
            tdf[c] = pd.to_datetime(tdf[c], unit="ms", utc=True)
    tdf.to_csv(out_dir / "trades.csv", index=False)

    # walk-forward: each year, trade the standard-profile config with the best record over all PRIOR years
    wf = []
    std = yearly[yearly.profile == "standard"]
    ylist = [y for y, _, _ in years]
    for i, y in enumerate(ylist[1:], start=1):
        past = std[std.year.isin(ylist[:i])]
        score = past.groupby("config")["return_pct"].apply(lambda r: float(np.prod(1 + r / 100)))
        pick = score.idxmax()
        row = std[(std.year == y) & (std.config == pick)].iloc[0]
        wf.append({"year": y, "picked": pick, "prior_growth_x": round(score.max(), 2), "return_pct": row.return_pct,
                   "max_drawdown_pct": row.max_drawdown_pct, "trades": row.trades, "btc_hold_pct": bh_year[y]["return_pct"]})
    wfd = pd.DataFrame(wf)
    wfd.to_csv(out_dir / "walk_forward.csv", index=False)

    # chart: top 4 standard configs + BTC hold, log scale
    fig, ax = plt.subplots(figsize=(12, 6))
    top = full[full.profile == "standard"].head(4).config.tolist()
    for k in top:
        ax.plot(curves[k].index, curves[k].to_numpy(), label=k.replace("|standard", ""), lw=1.3)
    daily = bh_curve.resample("1D").last()
    ax.plot(daily.index, daily.to_numpy(), "--", label="buy & hold BTC", lw=1.6, color="grey")
    ax.set_yscale("log")
    ax.axhline(bal, color="black", lw=0.6)
    ax.set_title(f"Equity, start {bal:.0f} USD, {cfg.venue_name} fees, standard risk (log scale)")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out_dir / "equity.png", dpi=110)
    plt.close(fig)

    (out_dir / "summary.md").write_text(summarize(cfg, full, yearly, wfd, bh_full, bh_year, regime, start_ms, end_ms))
    return out_dir


def summarize(cfg, full, yearly, wfd, bh_full, bh_year, regime, start_ms, end_ms) -> str:
    fmt = lambda ms: datetime.fromtimestamp(ms / 1000, timezone.utc).strftime("%Y-%m-%d")  # noqa: E731
    cols = ["config", "trades", "trades_per_month", "win_rate", "avg_R", "profit_factor", "return_pct",
            "max_drawdown_pct", "fees", "funding", "limit_fill_rate", "kill_switch_hits"]
    piv = yearly.pivot_table(index="config", columns="year", values="return_pct")
    piv["years_positive"] = (piv > 0).sum(axis=1)
    piv = piv.sort_values("years_positive", ascending=False)
    yrs = " | ".join(f"{y} {regime[y]} {v['return_pct']:+.0f}%" for y, v in bh_year.items())
    return "\n".join([
        "# Backtest summary", "",
        f"Period {fmt(start_ms)} to {fmt(end_ms)}. Venue rules/fees: {cfg.venue_name}. Prices: Binance futures. "
        f"Start {cfg.sim['starting_balance']:.0f} USD. No AI.", "",
        f"Buy & hold BTC over the whole period: {bh_full['return_pct']:+.1f}% (max drawdown {bh_full['max_drawdown_pct']}%).",
        f"BTC by year: {yrs}", "",
        "## Whole period, one continuous run per config", "", "```", full[cols].to_string(index=False), "```", "",
        "## Return % by calendar year (each year starts fresh at the starting balance)", "", "```",
        piv.round(1).to_string(), "```", "",
        "## Walk-forward (each year trade the config that had done best in all previous years)", "", "```",
        wfd.to_string(index=False) if len(wfd) else "(not enough years)", "```", ""])


# ---------------------------------------------------------------------------- intraday swing backtest
INTRADAY_SETS = {"id_pullback": ["id_pullback"], "id_asia_break": ["id_asia_break"],
                 "id_failed_break": ["id_failed_break"], "id_flush": ["id_flush"],
                 "all_four": ["id_pullback", "id_asia_break", "id_failed_break", "id_flush"]}


def run_intraday_backtest(cfg: Config, start: str = "2020-07-01", out_dir: Path | None = None,
                          profiles=("intraday_standard", "intraday_aggressive"), entries=("limit", "market"),
                          sets: dict | None = None, rules: list | None = None, setups_cache: list | None = None) -> Path:
    """The pre-registered intraday swing setups (scanner id_*, planner.intraday_plan): decisions every 15m."""
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from .planner import intraday_plan

    step = TF_MS["15m"]
    end_ms = (int(datetime.now(timezone.utc).timestamp() * 1000) // DECIDE_MS) * DECIDE_MS
    start_ms = int(datetime.fromisoformat(start).replace(tzinfo=timezone.utc).timestamp() * 1000)
    half_spread = 0.5 / 1e4
    out_dir = out_dir or cfg.root / "data" / "backtests" / ("intraday-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M"))
    out_dir.mkdir(parents=True, exist_ok=True)
    datas = {s: load_symbol(cfg, s, start_ms, end_ms) for s in cfg.symbols}
    scanner = Scanner({**cfg.scanner, "playbooks": list(INTRADAY_SETS["all_four"])})
    setups = [s for d in datas.values() for s in scan_history(d, scanner, start_ms, end_ms, half_spread, step)]
    log.info("%d intraday setups", len(setups))
    years = year_bounds(start_ms, end_ms)
    bal = float(cfg.sim["starting_balance"])
    full_rows, year_rows, curves, all_trades = [], [], {}, []
    if rules:
        from .filters import blocked_by
        setups = [s for s in setups if not blocked_by(rules, s.to_dict())]
    for (ps, pbs), entry, profile in itertools.product((sets or INTRADAY_SETS).items(), entries, profiles):
        sel = [s for s in setups if s.playbook in pbs]
        fn = (lambda e: (lambda sd: intraday_plan(sd, e)))(entry)
        name = f"{ps}|{entry}|{profile}"
        r = simulate(name, cfg, datas, sel, profile, start_ms, end_ms, half_spread, {}, decide_ms=step, plan_fn=fn)
        m = r.metrics()
        weeks = (end_ms - start_ms) / (7 * 86_400_000)
        full_rows.append({"config": name, "setup": ps, "entry": entry, "profile": profile,
                          "trades_per_week": round(m["trades"] / weeks, 2), **m})
        curves[name] = r.equity
        all_trades += [{**t, "config": name} for t in r.trades]
        for y, lo, hi in years:
            ry = simulate(name, cfg, datas, sel, profile, lo, hi, half_spread, {}, decide_ms=step, plan_fn=fn)
            year_rows.append({"config": name, "setup": ps, "entry": entry, "profile": profile, "year": y, **ry.metrics()})
        log.info("%s: %s", name, m)
    btc = next((d for s, d in datas.items() if s.startswith("BTC")), next(iter(datas.values())))
    bh_full, bh_curve = buy_and_hold(btc, start_ms, end_ms, bal, cfg.sim["taker_fee"])
    bh_year = {y: buy_and_hold(btc, lo, hi, bal, cfg.sim["taker_fee"])[0] for y, lo, hi in years}
    regime = {y: ("bull" if v["return_pct"] > 20 else "bear" if v["return_pct"] < -20 else "sideways")
              for y, v in bh_year.items()}
    full = pd.DataFrame(full_rows).sort_values("return_pct", ascending=False)
    yearly = pd.DataFrame(year_rows)
    yearly["regime"] = yearly["year"].map(regime)
    full.to_csv(out_dir / "results_full.csv", index=False)
    yearly.to_csv(out_dir / "results_by_year.csv", index=False)
    tdf = pd.DataFrame(all_trades)
    if len(tdf):
        for c in ("opened", "closed"):
            tdf[c] = pd.to_datetime(tdf[c], unit="ms", utc=True)
    tdf.to_csv(out_dir / "trades.csv", index=False)
    wf = []
    std = yearly[yearly.profile == profiles[0]]
    ylist = [y for y, _, _ in years]
    for i, y in enumerate(ylist[1:], start=1):
        past = std[std.year.isin(ylist[:i])]
        score = past.groupby("config")["return_pct"].apply(lambda r: float(np.prod(1 + r / 100)))
        pick = score.idxmax()
        row = std[(std.year == y) & (std.config == pick)].iloc[0]
        wf.append({"year": y, "picked": pick, "prior_growth_x": round(score.max(), 2), "return_pct": row.return_pct,
                   "max_drawdown_pct": row.max_drawdown_pct, "trades": row.trades, "btc_hold_pct": bh_year[y]["return_pct"]})
    wfd = pd.DataFrame(wf)
    wfd.to_csv(out_dir / "walk_forward.csv", index=False)
    fig, ax = plt.subplots(figsize=(12, 6))
    for k in full[full.profile == profiles[0]].head(5).config.tolist():
        ax.plot(curves[k].index, curves[k].to_numpy(), label=k, lw=1.2)
    daily = bh_curve.resample("1D").last()
    ax.plot(daily.index, daily.to_numpy(), "--", color="grey", label="buy & hold BTC")
    ax.set_yscale("log")
    ax.axhline(bal, color="black", lw=0.6)
    ax.set_title(f"Intraday swing setups, start {bal:.0f} USD, {cfg.venue_name} fees (log scale)")
    ax.legend(fontsize=8)
    fig.tight_layout()
    fig.savefig(out_dir / "equity.png", dpi=110)
    plt.close(fig)
    cols = ["config", "trades", "trades_per_week", "win_rate", "avg_R", "profit_factor", "return_pct",
            "max_drawdown_pct", "fees", "funding", "limit_fill_rate", "kill_switch_hits"]
    piv = yearly.pivot_table(index="config", columns="year", values="return_pct")
    piv["years_positive"] = (piv > 0).sum(axis=1)
    yrs = " | ".join(f"{y} {regime[y]} {v['return_pct']:+.0f}%" for y, v in bh_year.items())
    text = "\n".join([
        "# Intraday swing backtest (pre-registered setups)", "",
        f"{datetime.fromtimestamp(start_ms / 1000, timezone.utc):%Y-%m-%d} to "
        f"{datetime.fromtimestamp(end_ms / 1000, timezone.utc):%Y-%m-%d}. {cfg.venue_name} fees/rules, Binance prices, "
        f"start {bal:.0f} USD, decisions every 15m, no AI.", "",
        f"Buy & hold BTC: {bh_full['return_pct']:+.1f}% (max drawdown {bh_full['max_drawdown_pct']}%). By year: {yrs}", "",
        "## Whole period", "```", full[cols].to_string(index=False), "```", "",
        "## Return % by year (fresh start each year)", "```", piv.sort_values("years_positive", ascending=False)
        .round(1).to_string(), "```", "",
        "## Walk-forward (each year: the config with the best record in all previous years)", "```",
        wfd.to_string(index=False) if len(wfd) else "-", "```", ""])
    (out_dir / "summary.md").write_text(text)
    return out_dir
