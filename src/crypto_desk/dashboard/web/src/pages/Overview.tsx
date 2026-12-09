import { ACCT_COLORS } from "../lib/format";
import { useMemo, useState } from "react";
import { Lines } from "../components/charts";
import { Empty, Num, Panel, Seg, Side, Skel, Spark } from "../components/ui";
import { usePoll } from "../lib/api";
import { ago, cls, dLondon, money, n2, pct, px, signed, tLondon } from "../lib/format";

type Period = "1d" | "1w" | "1m" | "all";
const PERIODS: [Period, string][] = [["1d", "1D"], ["1w", "1W"], ["1m", "1M"], ["all", "All"]];

export default function Overview({ ov }: { ov: any }) {
  const [period, setPeriod] = useState<Period>("all");
  const [hidden, setHidden] = useState<Set<string>>(new Set());
  const { data: an } = usePoll<any>(`/api/analytics?period=${period}`, 30000);
  const accts: any[] = ov?.accounts || [];
  const colors: Record<string, string> = { ...ACCT_COLORS, ...Object.fromEntries(accts.map((a) => [a.id, a.color])) };
  const byId = Object.fromEntries(accts.map((a) => [a.id, a]));
  const ret = (k: string) => { const s = an?.equity?.[k]; return s?.length ? s[s.length - 1][1] : null; };
  const dd = (k: string) => { const s = an?.drawdown?.[k]; return s?.length ? Math.min(...s.map((p: any) => p[1])) : null; };

  const lines = useMemo(() => {
    if (!an) return [];
    const L = [["id_plain", colors.id_plain, false], ["id_ai", colors.id_ai, false], ["id_aggr", colors.id_aggr, false], ["main_sma200", colors.main_sma200, false],
               ["hold_btc", "#6d7480", true]] as const;
    return L.filter(([k]) => an.equity[k]).map(([k, c, dash]) => ({ id: k, color: c || "#888", data: an.equity[k], dashed: dash, visible: !hidden.has(k) }));
  }, [an, hidden, ov]);
  const ddLines = useMemo(() => !an ? [] : ["id_plain", "id_ai", "id_aggr"].filter((k) => an.drawdown[k])
    .map((k) => ({ id: k, color: colors[k] || "#888", data: an.drawdown[k], area: true, visible: !hidden.has(k) })), [an, hidden, ov]);

  if (!ov) return <div className="page"><Skel h={120} /><div style={{ height: 12 }} /><Skel h={300} /></div>;
  const rules = an?.accounts?.id_plain, ai = an?.accounts?.id_ai;
  const intr = ov.heartbeat.find((j: any) => j.job === "intraday");
  return (
    <div className="page">
      <div className="sect"><h2>Is it working?</h2><span className="hint">intraday accounts, net of fees and funding · ${(ov?.accounts?.[0]?.start ?? 2000).toLocaleString("en-GB")} start each</span>
        <div style={{ marginLeft: "auto" }}><Seg value={period} options={PERIODS} onChange={setPeriod} /></div></div>
      <div className="hero">
        <div>
          <span className="label">AI edge over rules</span>
          <div className={`big ${cls((ret("id_ai") ?? 0) - (ret("id_plain") ?? 0))}`}>
            <Num value={ret("id_ai") != null && ret("id_plain") != null ? (ret("id_ai")! - ret("id_plain")!) : null} format={(x) => signed(x) + " pts"} />
          </div>
          <div className="sub"><span>difference in % return, {PERIODS.find((p) => p[0] === period)![1]}</span>
            <span>AI bill ${n2.format(ov.ai.all_time)} so far</span></div>
        </div>
        {[["id_ai", "With AI"], ["id_plain", "Rules only"]].map(([k, l]) => (
          <div key={k}>
            <span className="label" style={{ display: "flex", alignItems: "center", gap: 8 }}><span className="sw" style={{ background: colors[k] }} />{l}</span>
            <div className={`mid ${cls(ret(k))}`}><Num value={ret(k)} format={(x) => pct(x)} /></div>
            <div className="sub"><span>{(an?.accounts?.[k]?.trades ?? 0)} trades</span>
              <span>PF {an?.accounts?.[k]?.profit_factor ?? "—"}</span><span>max DD {pct(dd(k))}</span></div>
          </div>
        ))}
        <div>
          <span className="label" style={{ display: "flex", alignItems: "center", gap: 8 }}><span className="dash" style={{ width: 12, borderTop: "2px dashed var(--muted)" }} />Hold BTC</span>
          <div className={`mid ${cls(ret("hold_btc"))}`}><Num value={ret("hold_btc")} format={(x) => pct(x)} /></div>
          <div className="sub"><span>benchmark over the same period</span><span>max DD {pct(dd("hold_btc"))}</span></div>
        </div>
      </div>

      <div className="sect" style={{ marginTop: 22 }}><h2>Accounts</h2><span className="hint">two intraday accounts are the experiment; three daily accounts are benchmarks</span></div>
      <div className="acards">
        {accts.map((a) => (
          <div className="acard" key={a.id}>
            <div className="who"><span className="sw" style={{ background: a.color }} />{a.label}<span className="tag">{a.group}</span></div>
            <div className="eq"><Num value={a.equity} format={(x) => money(x)} /></div>
            <div className="row"><span className={cls(a.pnl)}>{signed(a.pnl)} · {pct(a.pnl_pct)}</span><span className="mut">today <span className={cls(a.today)}>{signed(a.today)}</span></span></div>
            <Spark values={a.spark} color={a.color} w={190} h={30} />
            <div className="foot">{a.halted ? <span className="neg">Halted · {a.halt_reason}</span>
              : a.positions.length || a.orders ? `${a.positions.length} open · ${a.orders} resting · ${a.trades} closed`
              : `${a.trades ? a.trades + " closed trades" : "No trades yet"} · flat`}</div>
          </div>
        ))}
      </div>

      <div className="grid" style={{ marginTop: 12 }}>
        <Panel className="c8" label="Equity · % return" right={
          <div className="legend">
            {[["id_plain", byId.id_plain?.label], ["id_ai", byId.id_ai?.label], ["id_aggr", byId.id_aggr?.label], ["main_sma200", byId.main_sma200?.label], ["hold_btc", "Hold BTC"]].map(([k, l]) => (
              <button key={k} className={`chip ${hidden.has(k!) ? "off" : ""}`} onClick={() => setHidden((h) => { const n = new Set(h); n.has(k!) ? n.delete(k!) : n.add(k!); return n; })}>
                {k === "hold_btc" ? <span className="dash" /> : <span className="sw" style={{ background: colors[k!] }} />}{l}
              </button>
            ))}
          </div>}>
          {lines.length ? <Lines lines={lines} height={270} format={(v) => pct(v)} /> : <Skel h={270} />}
          <div className="label" style={{ margin: "14px 0 6px" }}>Drawdown · underwater</div>
          {ddLines.length ? <Lines lines={ddLines} height={110} format={(v) => pct(v)} /> : <Skel h={110} />}
        </Panel>
        <div className="c4" style={{ display: "flex", flexDirection: "column", gap: 12 }}>
          <Panel label="Heartbeat">
            <div className="rows">
              {ov.heartbeat.map((j: any) => (
                <div className="r" key={j.job}>
                  <span className={`dot ${j.status === "ok" ? "ok" : j.status === "late" ? "late" : ""}`} />
                  <div className="grow"><div>{j.job === "intraday" ? "Intraday · every 15 min" : "Daily · hourly"}</div>
                    <div className="sub">last {j.last ? `${tLondon(j.last)} · ${ago(j.last)}` : "never"} · {j.next ? (j.next < Date.now() ? "next due now" : `next ${tLondon(j.next)}`) : ""}</div></div>
                  <span className={`num ${j.errors_24h ? "neg" : "mut"}`} style={{ fontSize: 11.5 }}>{j.errors_24h ? `${j.errors_24h} errors` : "no errors"}</span>
                </div>
              ))}
            </div>
          </Panel>
          <Panel label="Risk · intraday" hint="limits the AI can't override">
            {ov.risk.length ? <div className="rows">{ov.risk.map((r: any) => (
              <div key={r.account} style={{ padding: "10px 0" }}>
                <div style={{ display: "flex", alignItems: "center", gap: 8 }}><span className="sw" style={{ background: colors[r.account] }} />{byId[r.account]?.label}
                  <span className="sub num" style={{ marginLeft: "auto" }}>kill switch ${money(r.kill_at)}</span></div>
                <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr 1fr", gap: 12, marginTop: 8 }}>
                  <div><div className="sub">Exposure</div><div className="num">{n2.format(r.exposure_x)}× <span className="mut">/ {r.max_lev}×</span></div>
                    <div className="meter" style={{ marginTop: 5 }}><i style={{ width: `${Math.min(100, (r.exposure_x / r.max_lev) * 100)}%` }} /></div></div>
                  <div><div className="sub">Today vs −3% stop</div><div className={`num ${cls(r.day_pct)}`}>{pct(r.day_pct)}</div>
                    <div className="meter" style={{ marginTop: 5 }}><i style={{ width: `${Math.min(100, Math.abs(Math.min(0, r.day_pct)) / Math.abs(r.day_limit_pct) * 100)}%`, background: "var(--neg)" }} /></div></div>
                  <div><div className="sub">From peak</div><div className={`num ${cls(r.from_peak_pct)}`}>{pct(r.from_peak_pct)}</div></div>
                </div>
              </div>))}</div> : <Empty title="Not started yet" />}
          </Panel>
        </div>
        <Panel className="c12" label="Open positions" hint="paper">
          {(() => {
            const rows = accts.flatMap((a) => a.positions.map((p: any) => ({ a, p })));
            if (!rows.length) return <Empty title="No open positions">last check {tLondon(intr?.last)} · the scanner looks every 15 min for a liquidation flush or failed breakout on BTC, ETH and SOL</Empty>;
            return (
              <table><thead><tr><th>Account</th><th>Coin</th><th>Side</th><th className="r">Size</th><th className="r">Entry</th><th className="r">Stop</th><th className="r">First target</th><th className="r">Opened</th></tr></thead>
                <tbody>{rows.map(({ a, p }, i) => (
                  <tr key={i}><td><span className="sw" style={{ background: a.color, marginRight: 8 }} />{a.label}</td><td className="num">{p.coin}</td><td><Side side={p.side} /></td>
                    <td className="r">{p.qty}</td><td className="r">{px(p.entry)}</td><td className="r neg">{px(p.stop)}</td>
                    <td className="r pos">{p.tp1 ? px(p.tp1) : <span className="mut">trailing</span>}</td><td className="r mut">{dLondon(p.opened)}</td></tr>))}</tbody></table>
            );
          })()}
        </Panel>
      </div>
    </div>
  );
}
