import pandas as pd
from datetime import datetime, timezone
from crypto_desk.config import load_config
from crypto_desk.daily_trend import (VARIANTS, FAST_VARIANTS, daily_frame, run_variant, run_blend, stats,
                                     yearly_returns, hold_curve)
cfg = load_config()
end = int(datetime.now(timezone.utc).timestamp() * 1000)
frames = {c: daily_frame(cfg, c, int(datetime(2019, 9, 1, tzinfo=timezone.utc).timestamp() * 1000), end) for c in ("BTC", "ETH")}
s0 = pd.Timestamp("2020-07-01", tz="UTC"); s1 = min(f.index[-1] for f in frames.values()) + pd.Timedelta(days=1)
curves, rows, yr = {}, [], {}
def add(name, r):
    curves[name] = r["equity"]; yr[name] = yearly_returns(r["equity"])
    st = stats(r["equity"], len(r["trades"]))
    rows.append({"variant": name, **st, "fees": round(r["fees"], 1), "funding": round(r["funding"], 1),
                 "kill_-25%_hit": st["max_drawdown_pct"] <= -25})
for v in VARIANTS + FAST_VARIANTS + ["x10_40|long_flat"]:
    add(v, run_variant(v, frames, s0, s1))
add("blend_50_100_200|long_flat", run_blend(frames, s0, s1))
idx = curves[VARIANTS[0]].index
h = hold_curve(frames, ["BTC"], idx); curves["hold_BTC"] = h; yr["hold_BTC"] = yearly_returns(h); rows.append({"variant": "hold_BTC", **stats(h)})
show = ["sma200|long_flat", "sma50|long_flat", "blend_50_100_200|long_flat", "x10_40|long_flat", "hold_BTC"]
df = pd.DataFrame(rows).set_index("variant")
print(df.loc[show].to_string()); print(pd.DataFrame(yr).T.loc[show].to_string())
def wf(cands):
    years = list(pd.DataFrame(yr).T.columns); level = 200.0; segs = []; picks = []
    for y in years[1:]:
        pe = pd.Timestamp(f"{y}-01-01", tz="UTC")
        best = max(cands, key=lambda v: stats(curves[v][curves[v].index < pe])["return_per_drawdown"] or -9)
        seg = curves[best][curves[best].index.year == int(y)]; prev = curves[best][curves[best].index < seg.index[0]]
        base = prev.iloc[-1]; segs.append(level * seg / base); level = float(level * seg.iloc[-1] / base); picks.append((y, best.split("|")[0]))
    return stats(pd.concat(segs)), picks
for name, c in (("original 8", VARIANTS), ("8 + blend + x10_40", VARIANTS + ["blend_50_100_200|long_flat", "x10_40|long_flat"]),
                ("all 12", VARIANTS + FAST_VARIANTS + ["blend_50_100_200|long_flat", "x10_40|long_flat"])):
    st, picks = wf(c); print("WF", name, {k: st[k] for k in ("total_return_pct", "cagr_pct", "max_drawdown_pct", "return_per_drawdown")}, picks)
for v in show:
    seg = curves[v][curves[v].index >= pd.Timestamp("2021-01-01", tz="UTC")]
    print("2021-> fixed", v, {k: stats(seg)[k] for k in ("total_return_pct", "cagr_pct", "max_drawdown_pct", "return_per_drawdown")})
for lo in ["2020-07-01", "2022-11-21", "2024-08-05", "2025-04-08"]:
    t0 = pd.Timestamp(lo, tz="UTC"); t1 = t0 + pd.Timedelta(days=90)
    print("rebound", lo, {v.split("|")[0]: round((curves[v].asof(t1) / curves[v].asof(t0) - 1) * 100, 1) for v in show})
