import { Empty, Panel, Skel } from "../components/ui";
import { usePoll } from "../lib/api";
import { cls, dLondon, money, n0, n2, SETUP, signed } from "../lib/format";

export default function Learning({ ov }: { ov: any }) {
  const { data: s } = usePoll<any>("/api/scorecard", 30000);
  const { data: sh } = usePoll<any>("/api/shadow", 60000);
  const { data: fl } = usePoll<any>("/api/filters", 60000);
  if (!s) return <div className="page"><Skel h={300} /></div>;
  const max = Math.max(s.losses_avoided, s.winners_blocked, s.ai_cost, 0.01);
  const bar = (v: number, c: string) => <div className="meter" style={{ height: 8 }}><i style={{ width: `${(v / max) * 100}%`, background: c }} /></div>;
  const acc = s.accuracy || {};
  const groups: any[] = sh?.groups || [];
  const bySetup: Record<string, any> = {};
  for (const g of groups) {
    const k = g.playbook;
    bySetup[k] ??= { n: 0, filled: 0, wins: 0, rsum: 0 };
    bySetup[k].n += g.n; bySetup[k].filled += g.filled || 0; bySetup[k].wins += g.wins || 0; bySetup[k].rsum += (g.avg_r || 0) * (g.filled || 0);
  }
  const verdictRows = ["approve", "veto"].map((v) => {
    const gs = groups.filter((g) => (v === "veto" ? g.ai === "veto" : g.ai === "approve" || g.ai === "tighten_stop"));
    const f = gs.reduce((a, g) => a + (g.filled || 0), 0), r = gs.reduce((a, g) => a + (g.avg_r || 0) * (g.filled || 0), 0);
    return { v, n: gs.reduce((a, g) => a + g.n, 0), avg: f ? r / f : null };
  });
  return (
    <div className="page">
      <div className="grid">
        <Panel className="c5" label="Is the AI earning its keep?">
          <div style={{ display: "flex", alignItems: "baseline", gap: 10 }}>
            <span className={`num ${cls(s.net_value)}`} style={{ fontSize: 34, letterSpacing: "-.04em" }}>{signed(s.net_value)}</span><span className="sub">USD net value so far</span></div>
          <div style={{ display: "grid", gridTemplateColumns: "130px 1fr 70px", gap: "10px 12px", alignItems: "center", marginTop: 14, fontSize: 12 }}>
            <span className="t2">Losses avoided</span>{bar(s.losses_avoided, "var(--pos)")}<span className="num pos" style={{ textAlign: "right" }}>+{money(s.losses_avoided)}</span>
            <span className="t2">Winners blocked</span>{bar(s.winners_blocked, "var(--neg)")}<span className="num neg" style={{ textAlign: "right" }}>−{money(s.winners_blocked)}</span>
            <span className="t2">AI bill (all time)</span>{bar(s.ai_cost, "var(--muted)")}<span className="num mut" style={{ textAlign: "right" }}>−{money(s.ai_cost)}</span>
          </div>
          <div className="sub" style={{ marginTop: 12 }}>{s.vetoes} vetoes, {s.vetoes_resolved} resolved · from what the rules-only account made on the exact setups the AI blocked.</div>
        </Panel>
        <Panel className="c7" label="Shadow scoreboard" hint="every setup the scanner saw, replayed against real prices">
          {!groups.length ? <Empty title="Nothing scored yet">Each setup is scored once its 24h window has played out ({sh?.pending ?? 0} waiting).</Empty> : <>
            <table><thead><tr><th>Setup</th><th className="r">Seen</th><th className="r">Would have filled</th><th className="r">Win rate</th><th className="r">Avg R</th></tr></thead>
              <tbody>{Object.entries(bySetup).map(([k, v]: any) => <tr key={k}><td>{SETUP[k] || k}</td><td className="r">{v.n}</td><td className="r">{v.filled}</td>
                <td className="r">{v.filled ? n0.format((100 * v.wins) / v.filled) + "%" : "—"}</td><td className={`r ${cls(v.rsum)}`}>{v.filled ? signed(v.rsum / v.filled) + "R" : "—"}</td></tr>)}</tbody></table>
            <div style={{ display: "grid", gridTemplateColumns: "1fr 1fr", gap: 12, marginTop: 14 }}>
              {verdictRows.map((r) => <div key={r.v} className="panel raised" style={{ padding: 12 }}>
                <div className="label">{r.v === "veto" ? "Setups the AI vetoed" : "Setups the AI approved"}</div>
                <div className={`num ${cls(r.avg)}`} style={{ fontSize: 22, marginTop: 8 }}>{r.avg == null ? "—" : signed(r.avg) + "R"}</div>
                <div className="sub">avg result if traded · {r.n} setups · {r.v === "veto" ? "negative = good veto" : "positive = good approval"}</div></div>)}
            </div></>}
        </Panel>
        <Panel className="c5" label="Call accuracy" hint="scored 24h later">
          {[["approve", "Approvals", "right if price moved the trade's way"], ["veto", "Vetoes", "right if price didn't move >2% the trade's way"]].map(([k, l, h]) => {
            const x = acc[k]; const share = x ? x.right / x.scored : 0;
            return <div key={k} style={{ padding: "8px 0" }}><div style={{ display: "flex", justifyContent: "space-between" }}><span>{l}</span>
              <span className="num">{x ? `${x.right}/${x.scored} · ${n0.format(share * 100)}%` : "—"}</span></div>
              <div className="meter" style={{ marginTop: 6 }}><i style={{ width: `${share * 100}%`, background: "var(--accent)" }} /><b style={{ left: "50%" }} /></div>
              <div className="sub" style={{ marginTop: 5 }}>{h}. The line marks a coin flip.</div></div>;
          })}
        </Panel>
        <Panel className="c7" label="Rules: active and proposed" hint="every proposal is backtested on 2020-2026 first">
          {(() => {
            const rows = [...(fl?.regime_rules || []).map((r: any) => ({ ...r, status: "regime filter" })), ...(fl?.active || []), ...(fl?.proposed || [])];
            if (!rows.length) return <Empty title="No rules yet">The weekly strategist proposes rules on Monday mornings.</Empty>;
            return <div className="rows">{rows.map((r: any, i: number) => {
              const o = r.evidence?.out_of_sample;
              return <div key={i} style={{ padding: "10px 0", display: "grid", gridTemplateColumns: "110px 1fr auto", gap: 12, alignItems: "baseline" }}>
                <span className={`chipv ${r.status === "proposed" ? "acc" : "pos"}`}>{r.status}</span>
                <div><div>{r.title}</div><div className="sub">{(r.conditions || []).map((c: any) => `${c.field} ${c.op} ${JSON.stringify(c.value)}`).join(" and ")}{r.side && r.side !== "both" ? ` · ${r.side} only` : ""}
                  {r.id ? ` · #${r.id}` : ""}</div>{r.rationale && <div className="sub">{r.rationale}</div>}</div>
                {o ? <span className="num" style={{ fontSize: 12, whiteSpace: "nowrap" }}>PF {o.baseline.profit_factor}→<span className={o.with_rule.profit_factor > o.baseline.profit_factor ? "pos" : "neg"}>{o.with_rule.profit_factor}</span></span> : <span />}
              </div>;
            })}</div>;
          })()}
        </Panel>
        <Panel className="c6" label="Lessons" hint="approve: uv run crypto-desk ai approve N --intraday">
          {s.lessons.length ? <div className="rows">{s.lessons.map((l: any) => (
            <div key={`${l.scope}${l.id}`} style={{ padding: "10px 0", display: "grid", gridTemplateColumns: "84px 1fr auto", gap: 12, alignItems: "baseline" }}>
              <span className={`chipv ${l.status === "approved" ? "pos" : l.status === "proposed" ? "acc" : ""}`}>{l.status}</span>
              <div><div>{l.text}</div><div className="sub">#{l.id} · {l.scope} · {l.source}</div></div><span className="sub num">{dLondon(l.ts)}</span></div>))}</div>
            : <Empty title="No lessons yet">The reviewer proposes one after each instructive closed trade.</Empty>}
        </Panel>
        <Panel className="c6" label="News radar · 24–48h" hint="headlines only">
          {s.news.length ? <table><thead><tr><th>Impact /10</th><th>Headline</th><th>Source</th><th className="r">Seen</th></tr></thead><tbody>
            {s.news.map((n: any, i: number) => <tr key={i}><td><span style={{ display: "inline-flex", gap: 2 }}>{[2, 4, 6, 8, 10].map((k) => <i key={k} style={{ width: 4, height: 10, borderRadius: 1,
              background: k <= n.severity ? (n.direction === "positive" ? "var(--pos)" : "var(--neg)") : "var(--hair-3)" }} />)}</span></td>
              <td>{n.title}</td><td className="mut">{n.source}</td><td className="r mut">{dLondon(n.scored_ts)}</td></tr>)}</tbody></table>
            : <Empty title="No significant headlines" />}
        </Panel>
      </div>
    </div>
  );
}
