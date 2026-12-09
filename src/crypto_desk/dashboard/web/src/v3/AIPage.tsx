// v3 AI & news: is the AI earning its keep, how often each call is right, what it costs, the news feed and lessons.
import { usePoll } from "../lib/api";
import { SETUP } from "./AgentDesk";
import { LearningCards } from "./LearningCards";
import { Badge, Card, dayTime, Empty, fmt, Gl, Rows, Sev, Tip, tone } from "./ui";

const AGENTS: Record<string, string> = { analyst: "Chart Analyst", challenger: "Risk Challenger", manager: "Trade Manager", reviewer: "Reviewer",
  strategist: "Strategist", news: "News Scout" };

export default function AIPage({ ov }: { ov: any }) {
  const { data: s } = usePoll<any>("/api/scorecard", 30000);
  const { data: sh } = usePoll<any>("/api/shadow", 60000);
  const { data: fl } = usePoll<any>("/api/filters", 60000);
  if (!s) return <div className="v3page"><Card><Rows n={10} h={24} /></Card></div>;
  const ai = ov?.ai || {};
  const acc = s.accuracy || {};
  const groups: any[] = sh?.groups || [];
  const verdict = (v: string) => {
    const gs = groups.filter((g) => (v === "veto" ? g.ai === "veto" : g.ai === "approve" || g.ai === "tighten_stop"));
    const f = gs.reduce((a, g) => a + (g.filled || 0), 0), r = gs.reduce((a, g) => a + (g.avg_r || 0) * (g.filled || 0), 0);
    return { n: gs.reduce((a, g) => a + g.n, 0), avg: f ? r / f : null };
  };
  const bySetup: Record<string, { n: number; filled: number; wins: number; rsum: number }> = {};
  for (const g of groups) {
    const b = (bySetup[g.playbook] ??= { n: 0, filled: 0, wins: 0, rsum: 0 });
    b.n += g.n; b.filled += g.filled || 0; b.wins += g.wins || 0; b.rsum += (g.avg_r || 0) * (g.filled || 0);
  }
  const share = (x?: any) => (x?.scored ? x.right / x.scored : null);
  const spentPct = ai.cap ? Math.min(100, (100 * (ai.spent || 0)) / ai.cap) : 0;
  const ag = Object.entries(ai.by_agent || {}) as [string, any][];
  const max = Math.max(s.losses_avoided, s.winners_blocked, s.ai_cost, 0.01);
  const rules = [...(fl?.regime_rules || []).map((r: any) => ({ ...r, status: "regime filter" })), ...(fl?.active || []), ...(fl?.proposed || [])];

  return (
    <div className="v3page aipage">
      <div className="kpis">
        <Kpi label="AI net value" tip="Losses the AI avoided by vetoing, minus winners it blocked, minus its whole bill. Measured on the rules account's result for the same setups."
          value={<span className={tone(s.net_value)}>{fmt.sUsd(s.net_value)}</span>} sub={s.vetoes ? `${s.vetoes_resolved} of ${s.vetoes} vetoes resolved` : "so far only the AI bill; no vetoes yet"} />
        <Kpi label="Vetoes right" tip="A veto is right if price did not move more than 2% the trade's way in the next 24h."
          value={share(acc.veto) == null ? "—" : `${Math.round(share(acc.veto)! * 100)}%`} sub={acc.veto ? `${acc.veto.right} of ${acc.veto.scored} scored` : "none scored yet"} />
        <Kpi label="Approvals right" tip="An approval is right if price moved the trade's way in the next 24h."
          value={share(acc.approve) == null ? "—" : `${Math.round(share(acc.approve)! * 100)}%`} sub={acc.approve ? `${acc.approve.right} of ${acc.approve.scored} scored` : "none scored yet"} />
        <Kpi label="AI bill this month" tip="Real money spent on Claude calls this calendar month. The bot stops calling the AI at the cap."
          value={fmt.usd(ai.spent)} sub={<><span className="meter3 wide"><i style={{ width: `${spentPct}%` }} /></span> of {fmt.usd(ai.cap, 0)} cap</>} />
      </div>

      <div className="ai-grid">
        <LearningCards />
        <Card title="Is the AI earning its keep?" icon="ai" sub="vetoes judged on what the rules account made on the same setups">
          <div className="bars">
            <span>Losses avoided</span><span className="meter3 wide"><i className="up" style={{ width: `${(s.losses_avoided / max) * 100}%` }} /></span><b className="num up">{s.losses_avoided ? "+" : ""}{fmt.usd(s.losses_avoided)}</b>
            <span>Winners blocked</span><span className="meter3 wide"><i className="dn" style={{ width: `${(s.winners_blocked / max) * 100}%` }} /></span><b className={`num ${s.winners_blocked ? "dn" : ""}`}>{s.winners_blocked ? "−" : ""}{fmt.usd(s.winners_blocked)}</b>
            <span>AI bill (all time)</span><span className="meter3 wide"><i className="mu" style={{ width: `${(s.ai_cost / max) * 100}%` }} /></span><b className="num tx2">−{fmt.usd(s.ai_cost)}</b>
          </div>
          <div className="vs">
            {(["approve", "veto"] as const).map((v) => { const r = verdict(v); return (
              <div key={v}><span>{v === "veto" ? "Setups the AI vetoed" : "Setups the AI approved"}</span>
                <b className={`num ${tone(r.avg)}`}>{r.avg == null ? "—" : fmt.r(r.avg)}</b>
                <small>average if traded · {r.n} setups · {v === "veto" ? "below zero = good vetoes" : "above zero = good approvals"}</small></div>); })}
          </div>
        </Card>

        <Card title="Cost by agent" icon="wallet" sub="this month" bodyClass="">
          {!ag.length ? <div className="body"><Empty title="No AI calls this month" /></div> : (
            <table className="t3"><thead><tr><th>Agent</th><th className="r">Calls</th><th className="r">Spent</th><th className="r">Per call</th></tr></thead>
              <tbody>{ag.sort((a, b) => b[1].usd - a[1].usd).map(([k, v]) => (
                <tr key={k}><td>{AGENTS[k] || k}</td><td className="r num">{v.calls}</td><td className="r num">{fmt.usd(v.usd, 3)}</td><td className="r num tx2">{fmt.usd(v.calls ? v.usd / v.calls : 0, 4)}</td></tr>))}</tbody></table>)}
        </Card>

        <Card title="Shadow scoreboard" icon="eye" sub="every setup the scanner saw, replayed on real prices, traded or not" bodyClass="">
          {!Object.keys(bySetup).length ? <div className="body"><Empty title="Nothing scored yet">Each setup is scored once its window has played out ({sh?.pending ?? 0} waiting).</Empty></div> : (
            <table className="t3"><thead><tr><th>Setup</th><th className="r">Seen</th><th className="r">Would fill</th><th className="r">Win rate</th><th className="r"><Gl k="R">Avg R</Gl></th></tr></thead>
              <tbody>{Object.entries(bySetup).map(([k, v]) => (
                <tr key={k}><td>{SETUP[k] || k}</td><td className="r num">{v.n}</td><td className="r num">{v.filled}</td>
                  <td className="r num">{v.filled ? Math.round((100 * v.wins) / v.filled) + "%" : "—"}</td>
                  <td className={`r num ${tone(v.filled ? v.rsum : null)}`}>{v.filled ? fmt.r(v.rsum / v.filled) : "—"}</td></tr>))}</tbody></table>)}
        </Card>

        <Card title="News" icon="news" sub="scored 0–10 by the News Scout; 4+ blocks trades against it, 6+ also closes them" bodyClass="">
          {!s.news.length ? <div className="body"><Empty icon="news" title="No significant headlines">Nothing scored 2 or more in the last day or two.</Empty></div> : (
            <ul className="newslist">{s.news.map((n: any, i: number) => (
              <li key={i}><Sev v={n.severity} />
                <div><div className="nt">{n.title}</div>
                  <div className="tx3">{n.source} · {dayTime(n.scored_ts)}{(n.coins || []).length ? ` · ${n.coins.join(", ")}` : ""}
                    {n.direction && <Badge t={n.direction === "positive" ? "up" : n.direction === "negative" ? "dn" : ""}>{n.direction}</Badge>}
                    {n.severity >= 6 ? <Badge t="dn">closes + halves size</Badge> : n.severity >= 4 ? <Badge t="ai">blocks trades against it</Badge> : null}</div>
                  {n.why && <div className="tx2 why">{n.why}</div>}</div></li>))}</ul>)}
        </Card>

        <Card title="Lessons" icon="flag" sub="proposed by the Reviewer; only ones the owner approves are used" bodyClass="">
          {!s.lessons.length ? <div className="body"><Empty title="No lessons yet">The Reviewer proposes one after each instructive closed trade.</Empty></div> : (
            <ul className="lessons">{s.lessons.map((l: any) => (
              <li key={`${l.scope}${l.id}`}><Badge t={l.status === "approved" ? "up" : l.status === "proposed" ? "ai" : ""}>{l.status}</Badge>
                <div><div>{l.text}</div><div className="tx3">#{l.id} · {l.scope} · {l.source} · {dayTime(l.ts)}</div></div></li>))}</ul>)}
        </Card>

        <Card title="Rules: active and proposed" icon="shield" sub="every proposal is backtested on 2020–2026 before it reaches the owner" bodyClass="">
          {!rules.length ? <div className="body"><Empty title="No extra rules yet">The Strategist proposes skip-rules on Monday mornings.</Empty></div> : (
            <ul className="lessons">{rules.map((r: any, i: number) => { const o = r.evidence?.out_of_sample; return (
              <li key={i}><Badge t={r.status === "proposed" ? "ai" : "up"}>{r.status}</Badge>
                <div><div>{r.title}</div><div className="tx3">{(r.conditions || []).map((c: any) => `${c.field} ${c.op} ${JSON.stringify(c.value)}`).join(" and ")}{r.side && r.side !== "both" ? ` · ${r.side} only` : ""}</div>
                  {o && <div className="tx2 num" style={{ fontSize: 11.5 }}>out-of-sample PF {o.baseline.profit_factor} → {o.with_rule.profit_factor}</div>}</div></li>); })}</ul>)}
        </Card>
      </div>
    </div>
  );
}

export function Kpi({ label, value, sub, tip }: { label: string; value: React.ReactNode; sub?: React.ReactNode; tip?: string }) {
  return (
    <div className="kpi">
      {tip ? <Tip title={label} body={tip}><span className="kl dotted">{label}</span></Tip> : <span className="kl">{label}</span>}
      <b className="kv num">{value}</b>
      {sub && <span className="ks">{sub}</span>}
    </div>
  );
}
