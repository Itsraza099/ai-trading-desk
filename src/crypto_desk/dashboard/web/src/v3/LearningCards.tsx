// Learning loop + self-healing cards (AI & news page): decision reviews, what was learned, health and change log.
import { useState } from "react";
import { usePoll } from "../lib/api";
import { SETUP } from "./AgentDesk";
import { Badge, Card, dayTime, Empty, fmt, Rows, Seg, Side, tone } from "./ui";

export function LearningCards() {
  const { data: d } = usePoll<any>("/api/learning", 60000);
  if (!d) return <Card><Rows n={6} h={22} /></Card>;
  return <><Reviews d={d} /><Learned r={d.rollup || {}} /><Health h={d.health || {}} changes={d.changes || []} /></>;
}

function Reviews({ d }: { d: any }) {
  const [f, setF] = useState<"mistakes" | "all">("mistakes");
  const list = (d.recent || []).filter((r: any) => (f === "all" ? true : r.verdict === "wrong"));
  return (
    <Card title="Decision reviews" icon="eye" className="span2" bodyClass=""
      sub="every take/skip call, checked a day later against what the trade would have done (net of fees)"
      right={<span className="tx3">{d.pending} waiting for their outcome</span>}>
      {!d.stages.length ? <div className="body"><Empty icon="eye" title="Nothing reviewed yet">Each call is judged once a day has passed and its would-be trade has played out.</Empty></div> : <>
        <table className="t3"><thead><tr><th>Who decided</th><th>Call</th><th className="r">Right</th><th className="r">Wrong</th><th className="r">No difference</th><th className="r">R saved / made</th></tr></thead>
          <tbody>{d.stages.map((g: any) => { const n = g.right + g.wrong; return (
            <tr key={g.stage}><td>{g.name}</td><td><Badge t={g.call === "skip" ? "" : "brand"}>{g.call}</Badge></td>
              <td className="r num">{g.right}{n ? <span className="tx3"> · {Math.round((100 * g.right) / n)}%</span> : null}</td>
              <td className={`r num ${g.wrong ? "dn" : ""}`}>{g.wrong}</td><td className="r num tx3">{g.no_difference}</td>
              <td className={`r num ${tone(g.r)}`}>{fmt.r(g.r)}</td></tr>); })}</tbody></table>
        <div className="tx3 note3">For skips, R saved is the loss avoided minus the wins missed. For takes, it is what the trades made. Read with care until there are dozens per row.</div>
        <div className="revhead"><b>Recent calls</b><Seg value={f} onChange={setF} options={[{ v: "mistakes", l: "Wrong calls" }, { v: "all", l: "All" }]} /></div>
        <ul className="revlist">{list.length ? list.slice(0, 25).map((r: any, i: number) => (
          <li key={i} className={r.verdict}>
            <div className="rv1"><b>{r.coin}</b> <Side s={r.direction} /> <span className="tx2">{SETUP[r.setup] || r.setup}</span>
              <span className="tx3">{dayTime(r.ts)}</span>
              <span className="rvr"><Badge t={r.verdict === "right" ? "up" : r.verdict === "wrong" ? "dn" : ""}>{r.verdict.replace("_", " ")}</Badge>
                <span className="tx2">{r.name}</span> <b className={`num ${tone(r.r_effect)}`}>{r.call === "skip" && r.verdict !== "no_difference" ? `${r.r_effect >= 0 ? "saved" : "missed"} ${fmt.n(Math.abs(r.r_effect), 2)}R` : fmt.r(r.r_effect)}</b></span></div>
            <div className="tx3">Would-be trade: {r.r_net == null ? "never filled" : fmt.r(r.r_net)}{r.move_4h != null ? ` · price ${fmt.pct(r.move_4h)} after 4h` : ""}{r.move_24h != null ? `, ${fmt.pct(r.move_24h)} after 24h (trade direction)` : ""}</div>
            {r.ai && <div className="rvai"><Badge t="ai" icon="ai">Reviewer</Badge> {r.ai.why_wrong}
              {r.ai.misleading_variables?.length > 0 && <div className="vars3">{r.ai.misleading_variables.map((v: string) => <span key={v}>{v}</span>)}</div>}
              <div className="tx3">{r.ai.kind === "bad_luck" ? "Looks like bad luck, not a pattern: no lesson." : r.ai.lesson ? <>Lesson #{r.lesson_id}: “{r.ai.lesson}”</> : "No reusable lesson."}</div></div>}
            {r.clear && !r.ai && <div className="tx3">Clear mistake: queued for a written review.</div>}
          </li>)) : <li className="tx3">No wrong calls in the recent reviews.</li>}</ul>
      </>}
    </Card>
  );
}

function Learned({ r }: { r: any }) {
  const news = r.news_calibration_30d || [], lv = r.levels_30d || [], cc = r.close_calls_7d;
  return (
    <Card title="What it's learning" icon="layers" sub={r.updated ? `daily roll-up · ${dayTime(r.updated)}` : "first roll-up after the next run"} bodyClass="body">
      <div className="learn-grid">
        <div><div className="sublabel">News: did the score match the move?</div>
          {news.length ? <table className="t3 mini"><thead><tr><th>Score</th><th className="r">Headlines</th><th className="r">Avg move 24h</th><th className="r">Direction right</th></tr></thead>
            <tbody>{news.map((n: any) => <tr key={n.severity}><td>{n.severity}</td><td className="r num">{n.n}</td><td className="r num">{n.avg_abs_move_24h_pct}%</td>
              <td className="r num">{n.direction_right_pct == null ? "—" : n.direction_right_pct + "%"}</td></tr>)}</tbody></table>
            : <div className="tx3">Headlines are checked a day after they're scored.</div>}</div>
        <div><div className="sublabel">Levels: did they hold?</div>
          {lv.length ? <table className="t3 mini"><thead><tr><th>Strength</th><th className="r">Tested</th><th className="r">Held</th></tr></thead>
            <tbody>{lv.map((x: any) => <tr key={x.strength}><td><span className="dots">{[1, 2, 3].map((i) => <i key={i} className={i <= x.strength ? "on" : ""} />)}</span></td>
              <td className="r num">{x.touched} of {x.levels}</td><td className="r num">{x.hold_rate_pct == null ? "—" : x.hold_rate_pct + "%"}</td></tr>)}</tbody></table>
            : <div className="tx3">Each brief's nearest support and resistance are checked over the next day.</div>}</div>
        <div><div className="sublabel">Close calls, last 7 days</div>
          {cc ? <div className="tx2">{cc.n} near misses; {cc.scored} played out; <b>{cc.would_have_worked}</b> would have gone the right way first.</div> : <div className="tx3">—</div>}</div>
      </div>
    </Card>
  );
}

const KIND: Record<string, [string, string]> = { heal: ["healed", "up"], rule_auto_applied: ["rule auto-applied", "ai"], rule_approved: ["rule approved", "ai"],
  rule_removed: ["rule removed", ""], rule_rejected: ["rule rejected", ""], lesson_trial: ["lesson on trial", "ai"],
  lesson_kept: ["lesson kept", "up"], lesson_removed: ["lesson removed", "dn"] };

function Health({ h, changes }: { h: any; changes: any[] }) {
  const s = h.server || {}, dk = h.desk || {};
  const problems = [...(s.problems || []), ...(dk.problems || [])];
  return (
    <Card title="Health & changes" icon="shield" sub="self-healing and every change the bot made to itself" bodyClass="body">
      <div className="health-row">
        <div className={`hs ${problems.length ? "bad" : "ok"}`}><span className="dot3" />{problems.length ? `${problems.length} need${problems.length === 1 ? "s" : ""} attention` : "All healthy"}</div>
        <span className="tx3">Server checked {s.checked ? dayTime(s.checked) : "—"} · disk {s.disk_used_pct ?? "—"}% · memory free {s.mem_free_mb ?? "—"} MB</span>
      </div>
      {problems.length > 0 && <ul className="probs">{problems.map((p: string, i: number) => <li key={i}>{p}</li>)}</ul>}
      <div className="sublabel">Change log</div>
      {changes.length ? <ul className="chlog">{changes.slice(0, 15).map((c, i) => (
        <li key={i}><Badge t={(KIND[c.kind] || ["", ""])[1]}>{(KIND[c.kind] || [c.kind])[0]}</Badge><div><div>{c.what}</div>
          <div className="tx3">{dayTime(c.ts)}{c.undo ? <> · undo: <code>{c.undo}</code></> : null}</div></div></li>))}</ul>
        : <div className="tx3">Nothing has needed healing or changing yet.</div>}
    </Card>
  );
}
