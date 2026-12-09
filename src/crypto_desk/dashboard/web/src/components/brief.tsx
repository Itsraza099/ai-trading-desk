import { cls, fundPct, n2, pct, px, tLondon } from "../lib/format";
import { CenterBar } from "./ui";

const SESS = [["asia", 0, 7], ["london", 7, 12], ["overlap", 12, 16], ["newyork", 16, 21], ["late", 21, 24]] as const;

export function SessionBand({ session, hour }: { session?: string; hour?: number }) {
  const h = hour ?? new Date().getUTCHours() + new Date().getUTCMinutes() / 60;
  return (
    <div className="sessions">
      {SESS.map(([s]) => <div key={s} className={session === s ? "on" : ""}>{s === "newyork" ? "NY" : s === "overlap" ? "LDN/NY" : s}</div>)}
      <span className="now" style={{ left: `calc(${(h / 24) * 100}% - 1px)` }} />
    </div>
  );
}

function Gauge({ label, value, max, fmt, hint }: { label: string; value?: number | null; max: number; fmt: (v: number) => string; hint?: string }) {
  return (
    <div className="gauge-row" title={hint}>
      <span className="t2">{label}</span><span className={`num ${cls(value)}`}>{value == null ? "—" : fmt(value)}</span>
      <div style={{ gridColumn: "1 / 3" }}><CenterBar value={value} max={max} /></div>
    </div>
  );
}

export function Ladder({ price, levels, dist }: { price: number; levels: Record<string, any>; dist: Record<string, number> }) {
  const names: Record<string, string> = { prev_day_high: "Prev day high", prev_day_low: "Prev day low", week_open: "Week open", vwap: "VWAP",
    asia_high: "Asia high", asia_low: "Asia low", round_above: "Round above", round_below: "Round below" };
  const items = Object.entries(names).filter(([k]) => typeof levels?.[k] === "number" && dist?.[k] != null && Math.abs(dist[k]) <= 6)
    .map(([k, n]) => ({ k, n, v: levels[k] as number, d: dist[k] }));
  items.sort((a, b) => b.d - a.d);
  const x = (d: number) => `${50 + (d / 6) * 48}%`;
  if (!items.length) return <div className="sub">No key level within 6 ATR.</div>;
  const row = (k: string, n: string, val: string, d: number | null) => (
    <div key={k} className="lv"><span className="nm">{n}</span>
      <span className="track">{d == null ? null : <i className={`dot ${d > 0 ? "up" : "dn"}`} style={{ left: x(d) }} />}<i className="now" /></span>
      <span className="v">{val}</span></div>);
  const above = items.filter((i) => i.d > 0), below = items.filter((i) => i.d <= 0);
  const fmt = (i: any) => `${px(i.v)} ${i.d > 0 ? "+" : ""}${i.d.toFixed(1)}`;
  return (
    <div className="ladder" title="Dots: each level's distance from price in 1h ATRs. Red above (resistance), green below (support).">
      {above.map((i) => row(i.k, i.n, fmt(i), i.d))}
      <div className="lv" style={{ color: "var(--accent)" }}><span className="nm" style={{ color: "var(--accent)" }}>Price now</span><span className="track"><i className="now" /></span><span className="v" style={{ color: "var(--accent)" }}>{px(price)}</span></div>
      {below.map((i) => row(i.k, i.n, fmt(i), i.d))}
      <div className="scale"><span /><div><span>−6 ATR</span><span>0</span><span>+6 ATR</span></div><span /></div>
    </div>
  );
}

export function BriefView({ b, compact = false }: { b: any; compact?: boolean }) {
  if (!b) return <div className="sub">No brief yet.</div>;
  const p = b.positioning || {}, v = b.volatility || {}, x = b.cross_asset || {}, st = b.structure || {};
  return (
    <div style={{ display: "grid", gap: 16 }}>
      <div style={{ display: "flex", alignItems: "center", gap: 10, flexWrap: "wrap" }}>
        <span className="chipv">{v.label ?? "regime ?"} vol · {v.regime_vs_normal ?? "—"}× normal</span>
        {["15m", "1h", "4h", "1d"].map((tf) => st[tf] && <span key={tf} className={`chipv ${st[tf].trend === "up" ? "pos" : "neg"}`}>{tf} {st[tf].trend}</span>)}
        {b.liquidation_proxy?.likely_liquidations && <span className="chipv acc">liquidations likely</span>}
      </div>
      <div><div className="label" style={{ marginBottom: 8 }}>Session (UTC)</div><SessionBand session={b.session} /></div>
      <div style={{ display: "grid", gridTemplateColumns: compact ? "1fr" : "1fr 1fr", gap: 16 }}>
        <div style={{ display: "grid", gap: 12 }}>
          <div className="label">Positioning</div>
          <Gauge label="Funding · Hyperliquid (8h)" value={p.funding_hl_8h} max={0.0005} fmt={fundPct} hint="Positive = longs pay shorts" />
          <Gauge label="Funding · Binance (8h)" value={p.funding_binanceusdm_8h} max={0.0005} fmt={fundPct} />
          <Gauge label="Open interest 1h" value={p.oi_change_1h_pct} max={3} fmt={(z) => pct(z)} />
          <Gauge label="Open interest 24h" value={p.oi_change_24h_pct} max={10} fmt={(z) => pct(z)} />
          <Gauge label="Order-book imbalance" value={p.book_imbalance} max={1} fmt={(z) => (z > 0 ? "+" : "") + n2.format(z) + (z > 0 ? " bids" : " asks")} />
          <Gauge label="Taker buy/sell 1h (−1)" value={p.taker_buy_sell_1h != null ? p.taker_buy_sell_1h - 1 : null} max={0.5} fmt={(z) => n2.format(z + 1)} />
          <div className="gauge-row"><span className="t2">Long/short accounts</span><span className="num">{p.long_short_account_ratio ?? "—"} <span className="mut">({p.long_accounts_pct ?? "—"}% long)</span></span></div>
          <div className="gauge-row"><span className="t2">Funding trend 24h</span><span className="num">{p.funding_trend ?? "—"}</span></div>
        </div>
        <div style={{ display: "grid", gap: 10, alignContent: "start" }}>
          <div className="label">Key levels · distance in 1h ATR</div>
          <Ladder price={b.price ?? b.last} levels={b.levels || {}} dist={b.distance_atr_1h || {}} />
          <div className="kvs" style={{ marginTop: 4 }}>
            {b.coin !== "BTC" && <><dt>BTC 1h / 24h</dt><dd><span className={cls(x.btc_change_1h_pct)}>{pct(x.btc_change_1h_pct)}</span> / <span className={cls(x.btc_change_24h_pct)}>{pct(x.btc_change_24h_pct)}</span></dd>
              <dt>Correlation to BTC</dt><dd>{x.corr_to_btc_48h ?? "—"}</dd></>}
            {b.plan && <><dt>Stop distance</dt><dd>{b.plan.stop_distance_pct}% · {b.plan.stop_distance_atr_1h} ATR</dd>
              <dt>Costs as share of risk</dt><dd className={b.plan.cost_as_share_of_risk > 0.25 ? "neg" : ""}>{pct(b.plan.cost_as_share_of_risk * 100, n2).replace("+", "")}</dd></>}
            {b.account && <><dt>Losing streak</dt><dd>{b.account.losing_streak}</dd></>}
            {b.setup_record?.backtest_2020_2026 && <><dt>Setup backtest PF</dt><dd>{b.setup_record.backtest_2020_2026.profit_factor}</dd></>}
          </div>
        </div>
      </div>
      {(b.macro_events_next_6h?.length > 0 || b.news_24h?.length > 0) && (
        <div style={{ display: "grid", gap: 6 }}>
          <div className="label">Events & news</div>
          {b.macro_events_next_6h?.map((e: any, i: number) => <div key={i} className="t2">◆ {e.name} <span className="mut num">{tLondon(e.ts)}</span></div>)}
          {b.news_24h?.map((n: any, i: number) => <div key={i} className="t2">{(n.severity_0_10 ?? n.severity) >= 4 ? "▲" : "·"} {n.severity_0_10 != null ? `${n.severity_0_10}/10` : ""} {n.title} <span className="mut">{n.source}</span></div>)}
        </div>
      )}
      {b.unavailable?.length > 0 && <div className="sub">Unavailable this run: {b.unavailable.join(", ")}</div>}
    </div>
  );
}
