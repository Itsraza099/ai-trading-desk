import { acctName } from "../lib/format";
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { BriefView } from "../components/brief";
import { Empty, Panel, Skel } from "../components/ui";
import { usePoll } from "../lib/api";
import { ago, dLondon, SETUP, tLondon } from "../lib/format";

// Layout: the pipeline left-to-right, top-to-bottom, plus the feedback loop.
const ORDER = ["news", "scanner", "brief", "analyst", "challenger", "risk", "executor", "manager", "reviewer", "strategist"];
const EDGES: [string, string, string][] = [
  ["scanner", "brief", "setup"], ["news", "brief", "headlines"], ["brief", "analyst", "brief + charts"], ["analyst", "challenger", "approved"],
  ["challenger", "risk", "not blocked"], ["risk", "executor", "sized order"], ["executor", "manager", "open position"],
  ["manager", "reviewer", "closed trade"], ["reviewer", "strategist", "lessons"], ["strategist", "scanner", "approved rules"],
];
const PIPE = ["scanner", "brief", "analyst", "challenger", "risk", "executor"];

export default function Desk() {
  const { data, loading } = usePoll<any>("/api/agents", 15000);
  const [sel, setSel] = useState<string | null>(null);
  const [pulse, setPulse] = useState(0);
  const wrap = useRef<HTMLDivElement>(null);
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [paths, setPaths] = useState<Record<string, string>>({});
  const lastRun = useRef<string | null>(null);

  useLayoutEffect(() => {
    const measure = () => {
      if (!wrap.current) return;
      const base = wrap.current.getBoundingClientRect();
      const box = (id: string) => { const r = refs.current[id]?.getBoundingClientRect(); return r && { x: r.left - base.left, y: r.top - base.top, w: r.width, h: r.height }; };
      const out: Record<string, string> = {};
      for (const [a, b] of EDGES) {
        const A = box(a), B = box(b);
        if (!A || !B) continue;
        const sameRow = Math.abs(A.y - B.y) < 10;
        if (sameRow) {
          const [l, r] = A.x < B.x ? [A, B] : [B, A];
          const y = A.y + A.h / 2;
          out[`${a}>${b}`] = A.x < B.x ? `M${l.x + l.w},${y} L${r.x},${y}` : `M${r.x},${y} L${l.x + l.w},${y}`;
        } else {
          const x1 = A.x + A.w / 2, y1 = A.y + (B.y > A.y ? A.h : 0), x2 = B.x + B.w / 2, y2 = B.y + (B.y > A.y ? 0 : B.h);
          const my = (y1 + y2) / 2;
          out[`${a}>${b}`] = `M${x1},${y1} C${x1},${my} ${x2},${my} ${x2},${y2}`;
        }
      }
      setPaths(out);
    };
    measure();
    const ro = new ResizeObserver(measure);
    if (wrap.current) ro.observe(wrap.current);
    return () => ro.disconnect();
  }, [data == null]);

  useEffect(() => {
    const r = data?.recent?.[0];
    const key = r ? `${r.ts}|${r.account}|${r.outcome}` : null;
    if (lastRun.current && key && key !== lastRun.current) setPulse((p) => p + 1);
    lastRun.current = key;
  }, [data]);

  if (loading && !data) return <div className="page"><Skel h={420} /></div>;
  const nodes: Record<string, any> = Object.fromEntries((data?.nodes || []).map((n: any) => [n.id, n]));
  const node = sel ? nodes[sel] : null;

  return (
    <div className="page">
      <div className="sect"><h2>The team</h2><span className="hint">every setup flows left to right; click any agent to see exactly what it saw and said</span>
        <div style={{ marginLeft: "auto", display: "flex", gap: 8 }}>
          <span className="chipv">AI {data?.ai_mode === "live" ? "live" : "stub"}</span>
          <button className="kbtn" onClick={() => setPulse((p) => p + 1)}>Replay hand-off</button>
        </div></div>
      <div className="panel">
        <div className="flow" ref={wrap}>
          <svg className="wires">
            <defs><marker id="arr" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z" fill="#343a44" /></marker></defs>
            {EDGES.map(([a, b, l]) => paths[`${a}>${b}`] && (
              <g key={`${a}${b}`}>
                <path d={paths[`${a}>${b}`]} fill="none" stroke="#2a2f37" strokeWidth="1.2" strokeDasharray={a === "strategist" || a === "news" ? "3 4" : undefined} markerEnd="url(#arr)" />
              </g>
            ))}
          </svg>
          <AnimatePresence>
            {pulse > 0 && PIPE.slice(0, -1).map((a, i) => {
              const p = paths[`${a}>${PIPE[i + 1]}`];
              return p ? (
                <motion.div key={`${pulse}-${a}`} style={{ position: "absolute", left: 0, top: 0, width: 8, height: 8, marginLeft: -4, marginTop: -4, borderRadius: 4,
                  background: "var(--accent)", boxShadow: "0 0 0 3px rgba(217,164,74,.18)", offsetPath: `path('${p}')`, zIndex: 2 } as any}
                  initial={{ offsetDistance: "0%", opacity: 0 }} animate={{ offsetDistance: "100%", opacity: [0, 1, 1, 0] }}
                  transition={{ delay: i * 0.45, duration: 0.55, ease: "easeInOut" }} />
              ) : null;
            })}
          </AnimatePresence>
          {ORDER.map((id, i) => {
            const n = nodes[id];
            if (!n) return null;
            const active = pulse > 0 && PIPE.includes(id);
            return (
              <motion.button key={`${id}-${active ? pulse : 0}`} ref={(el) => (refs.current[id] = el)} className={`node ${sel === id ? "sel" : ""}`} onClick={() => setSel(id)}
                animate={active ? { borderColor: ["#262b33", "#d9a44a", "#262b33"] } : {}} transition={{ delay: PIPE.indexOf(id) * 0.45, duration: 0.9 }}>
                <div className="nh"><span className={n.kind === "ai" ? "aimark" : "codemark"} /><span className="nm">{n.name}</span><span className="kind">{n.model}</span></div>
                <div className="sum">{n.summary}</div>
                <div className="nf"><span className={`st ${n.state}`}>{n.state}</span><span>{n.last_ts ? ago(n.last_ts) : "—"}</span></div>
              </motion.button>
            );
          })}
        </div>
      </div>

      <div className="grid" style={{ marginTop: 12 }}>
        <Panel className="c7" label="Latest hand-offs" hint="each setup through both accounts">
          {data?.recent?.length ? (
            <table><thead><tr><th>When</th><th>Coin</th><th>Setup</th><th>Account</th><th>Outcome</th></tr></thead><tbody>
              {data.recent.map((r: any, i: number) => (
                <tr key={i}><td className="num mut">{dLondon(r.ts)}</td><td className="num">{r.coin}</td>
                  <td>{SETUP[r.setup] || r.setup} <span className={`side ${r.direction}`}>{String(r.direction).toUpperCase()}</span></td>
                  <td>{acctName(r.account)}</td>
                  <td><span className={`chipv ${r.outcome === "ordered" ? "pos" : r.outcome === "rejected_ai" ? "acc" : "neg"}`}>{String(r.outcome).replace("_", " ")}</span></td></tr>))}
            </tbody></table>) : <Empty title="No setups yet">The scanner checks every 15 minutes. Hand-offs appear here and animate on the flow above.</Empty>}
        </Panel>
        <Panel className="c5" label="Who does what">
          <div className="rows">{ORDER.map((id) => nodes[id] && (
            <div className="r" key={id} style={{ alignItems: "flex-start" }}><span className={nodes[id].kind === "ai" ? "aimark" : "codemark"} style={{ marginTop: 6 }} />
              <div className="grow"><div>{nodes[id].name} <span className="mut num" style={{ fontSize: 11 }}>{nodes[id].model}</span></div><div className="sub">{nodes[id].role}</div></div></div>))}</div>
        </Panel>
      </div>

      <AnimatePresence>
        {node && (
          <>
            <motion.div className="scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setSel(null)} />
            <motion.aside className="drawer" initial={{ x: 40, opacity: 0 }} animate={{ x: 0, opacity: 1 }} exit={{ x: 40, opacity: 0 }} transition={{ duration: 0.22 }}>
              <div className="dh"><span className={node.kind === "ai" ? "aimark" : "codemark"} /><b>{node.name}</b><span className="mut num">{node.model}</span>
                <span className={`st ${node.state}`} style={{ marginLeft: "auto" }}>{node.state}</span>
                <button className="kbtn" onClick={() => setSel(null)}>Close <kbd>Esc</kbd></button></div>
              <div className="db"><NodeDetail n={node} /></div>
            </motion.aside>
          </>
        )}
      </AnimatePresence>
    </div>
  );
}

export function NodeDetail({ n }: { n: any }) {
  const o = n.output;
  const d = o?.detail;
  return (
    <div style={{ display: "grid", gap: 16 }}>
      <p className="t2" style={{ margin: 0 }}>{n.role}</p>
      <div className="kvs"><dt>Last activity</dt><dd>{n.last_ts ? `${dLondon(n.last_ts)} · ${ago(n.last_ts)}` : "—"}</dd></div>
      {!o && <Empty title="Nothing yet">This agent hasn't run since the bot started.</Empty>}
      {n.id === "brief" && o && <BriefView b={o} />}
      {["analyst", "challenger", "manager"].includes(n.id) && d && (
        <div style={{ display: "grid", gap: 10 }}>
          <div className="label">Verdict</div>
          <div><span className={`chipv ${o.verdict === "veto" || o.verdict === "exit" ? "acc" : "pos"}`}>{o.verdict}</span>
            {d.size_factor != null && d.size_factor < 1 && <span className="chipv acc" style={{ marginLeft: 6 }}>size × {d.size_factor}</span>}</div>
          <p className="t2" style={{ margin: 0 }}>{d.reasons || (d.objections || []).join("; ") || "—"}</p>
          {d.key_variables?.length > 0 && <div className="vars">{d.key_variables.map((k: string) => <span key={k}>{k}</span>)}</div>}
          {d.objections?.length > 0 && <ul className="t2" style={{ margin: 0, paddingLeft: 18 }}>{d.objections.map((x: string, i: number) => <li key={i}>{x}</li>)}</ul>}
          {d.chart_read && <><div className="label">Chart reading</div><dl className="kvs" style={{ gridTemplateColumns: "1fr" }}>
            {Object.entries(d.chart_read).filter(([, v]) => v).map(([k, v]) => <div key={k}><dt>{k.replace("_", " ")}</dt><dd style={{ textAlign: "left", fontFamily: "var(--sans)", color: "var(--text-2)" }}>{String(v)}</dd></div>)}</dl></>}
          {o.chart && <img className="thumb" src={`/charts/${encodeURIComponent(o.chart)}`} alt="15m chart the analyst saw" />}
          <div className="sub">{o.coin} · {o.kind} · {tLondon(o.ts)}{o.correct != null ? ` · scored ${o.correct ? "right" : "wrong"} (${o.move_pct}%)` : ""}</div>
        </div>
      )}
      {n.id === "risk" && o && (
        <div className="kvs">{Object.entries(o.checks || {}).map(([k, v]) => <><dt key={k}>{k.replace(/_/g, " ")}</dt><dd className={v ? "pos" : "neg"}>{String(v)}</dd></>)}
          <dt>Size</dt><dd>{o.qty} @ {o.leverage}×</dd><dt>Risk</dt><dd>${o.risk_usd}</dd></div>
      )}
      {n.id === "news" && (o?.items?.length ? o.items.map((x: any, i: number) => <div key={i} className="t2">{x.severity >= 4 ? "▲" : "·"} {x.severity}/10 {x.title} <span className="mut">{x.source}</span></div>)
        : <Empty title="No significant headlines in 24h" />)}
      {n.id === "strategist" && o && (
        <div style={{ display: "grid", gap: 10 }}><p className="t2" style={{ margin: 0 }}>{o.summary}</p>
          {(o.proposals || []).map((p: any, i: number) => <div key={i} className="panel raised" style={{ padding: 12 }}><b>{p.title}</b><div className="sub">{p.rationale}</div>
            {p.evidence && <div className="num" style={{ marginTop: 6, fontSize: 12 }}>out-of-sample PF {p.evidence.out_of_sample.baseline.profit_factor} → {p.evidence.out_of_sample.with_rule.profit_factor} · {p.evidence.verdict.replace("_", " ")}</div>}</div>)}</div>
      )}
      {["scanner", "executor", "reviewer"].includes(n.id) && o && <pre className="json">{JSON.stringify(o, null, 1)}</pre>}
    </div>
  );
}
