// v3 Agent Desk: the live agent graph. Each node shows what it last received and what it decided; links show the
// hand-offs; pick a run to watch that setup flow through (and see where it stopped). Click a node for full detail.
import { AnimatePresence, motion } from "motion/react";
import { useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { usePoll } from "../lib/api";
import { NodeDetail } from "../pages/Desk";
import { Badge, Card, CoinIcon, dayTime, ago, Empty, fmt, Icon, Rows, Side, Tip } from "./ui";

type Pos = { r: number; c: number };
const LAYOUT: Record<string, Pos> = {
  news: { r: 1, c: 1 }, levels: { r: 1, c: 2 }, scanner: { r: 1, c: 3 },
  brief: { r: 2, c: 1 }, analyst: { r: 2, c: 2 }, challenger: { r: 2, c: 3 }, risk: { r: 2, c: 4 }, executor: { r: 2, c: 5 },
  strategist: { r: 3, c: 3 }, reviewer: { r: 3, c: 4 }, manager: { r: 3, c: 5 },
};
const EDGES: { a: string; b: string; l: string; loop?: boolean }[] = [
  { a: "news", b: "brief", l: "scored headlines" }, { a: "levels", b: "brief", l: "support / resistance" }, { a: "scanner", b: "brief", l: "setup" },
  { a: "brief", b: "analyst", l: "brief" }, { a: "analyst", b: "challenger", l: "OK" }, { a: "challenger", b: "risk", l: "OK" },
  { a: "risk", b: "executor", l: "order" }, { a: "executor", b: "manager", l: "open position" }, { a: "manager", b: "reviewer", l: "closed" },
  { a: "reviewer", b: "strategist", l: "lessons" }, { a: "strategist", b: "scanner", l: "approved rules", loop: true },
];
export const PIPE = ["scanner", "brief", "analyst", "challenger", "risk", "executor"];
export const ACC: Record<string, [string, string]> = { id_plain: ["Rules", "#8a96a8"], id_ai: ["AI", "#e3a948"], id_aggr: ["AI 3%", "#d0709a"], id_range: ["Range", "#4f8cff"] };
export const OUT: Record<string, [string, string]> = {
  ordered: ["ordered", "up"], rejected_ai: ["AI veto", "ai"], rejected_risk: ["risk: no", "dn"], filtered: ["filtered", ""],
  rejected_news: ["news block", "dn"], throttled: ["logged (cost cap)", ""], order_failed: ["failed", "dn"],
};
export const SETUP: Record<string, string> = { id_flush: "Liquidation flush", id_donchian4h: "4h breakout", id_range: "Range bounce", id_failed_break: "Failed breakout" };
type St = "pass" | "veto" | "block" | "skip";

/** How far a run got: each pipeline stage's result. */
export function stages(run: any): Record<string, { st: St; note: string }> {
  const outs = Object.values(run.accounts || {}).map((a: any) => a.outcome as string);
  const any = (o: string) => outs.includes(o);
  const s: Record<string, { st: St; note: string }> = { scanner: { st: "pass", note: (run.reasons || []).join("; ") } };
  if (any("rejected_news") || any("filtered")) {
    s.brief = { st: "block", note: any("rejected_news") ? "Blocked by a news story against the trade" : "Skipped by a regime filter" };
    return s;
  }
  s.brief = { st: "pass", note: "Context built: structure, levels, positioning, news, costs" };
  if (run.analyst) s.analyst = { st: run.analyst.verdict === "veto" ? "veto" : "pass", note: run.analyst.text || run.analyst.verdict };
  else s.analyst = { st: "skip", note: any("throttled") ? "Not reviewed: AI cost cap for range candidates" : "Rules-only account: no AI review" };
  if (s.analyst.st === "veto") return s;
  if (run.challenger) s.challenger = { st: run.challenger.severity === "serious" ? "block" : "pass", note: run.challenger.text || `objections: ${run.challenger.severity}` };
  else s.challenger = { st: "skip", note: "Nothing to challenge" };
  if (s.challenger.st === "block" && !any("ordered")) return s;
  if (any("ordered")) s.risk = { st: "pass", note: "Sized at 1% risk, within limits" };
  else if (any("rejected_risk")) {
    const why = Object.values(run.accounts).map((a: any) => (a.risk_reasons || []).join(", ")).filter(Boolean)[0];
    s.risk = { st: "block", note: why || "Outside the risk limits" };
    return s;
  } else if (any("throttled")) return s;
  s.executor = any("ordered") ? { st: "pass", note: "Maker limit order placed in the paper simulator" } : { st: "skip", note: "No order" };
  return s;
}

export default function AgentDesk() {
  const { data, loading } = usePoll<any>("/api/agents", 15000);
  const [sel, setSel] = useState<string | null>(null);
  const [runIx, setRunIx] = useState(0);
  const [play, setPlay] = useState(0);
  const wrap = useRef<HTMLDivElement>(null);
  const refs = useRef<Record<string, HTMLButtonElement | null>>({});
  const [paths, setPaths] = useState<Record<string, { d: string; mx: number; my: number }>>({});
  const lastKey = useRef<string | null>(null);
  const nodes: Record<string, any> = useMemo(() => Object.fromEntries((data?.nodes || []).map((n: any) => [n.id, n])), [data]);
  const runs: any[] = data?.runs || [];
  const run = runs[runIx];
  const st = run ? stages(run) : {};

  useLayoutEffect(() => {
    const measure = () => {
      if (!wrap.current) return;
      const base = wrap.current.getBoundingClientRect();
      const box = (id: string) => { const r = refs.current[id]?.getBoundingClientRect(); return r && { x: r.left - base.left, y: r.top - base.top, w: r.width, h: r.height }; };
      const out: Record<string, { d: string; mx: number; my: number }> = {};
      for (const e of EDGES) {
        const A = box(e.a), B = box(e.b);
        if (!A || !B) continue;
        let d: string, mx: number, my: number;
        if (Math.abs(A.y - B.y) < 8) {                       // same row: straight across
          const y = A.y + A.h / 2, x1 = A.x < B.x ? A.x + A.w : A.x, x2 = A.x < B.x ? B.x : B.x + B.w;
          d = `M${x1},${y} L${x2},${y}`; mx = (x1 + x2) / 2; my = y;
        } else if (e.loop) {                                  // strategist back up to the scanner, around the right
          const x1 = A.x + A.w / 2, y1 = A.y + A.h, x2 = B.x + B.w / 2, y2 = B.y;
          const yb = y1 + 22, yt = y2 - 22, xr = base.width - 10;
          d = `M${x1},${y1} L${x1},${yb} L${xr},${yb} L${xr},${yt} L${x2},${yt} L${x2},${y2}`; mx = xr; my = (yb + yt) / 2;
        } else {
          const down = B.y > A.y;
          const x1 = A.x + A.w / 2, y1 = down ? A.y + A.h : A.y, x2 = B.x + B.w / 2, y2 = down ? B.y : B.y + B.h, m = (y1 + y2) / 2;
          d = `M${x1},${y1} C${x1},${m} ${x2},${m} ${x2},${y2}`; mx = (x1 + x2) / 2; my = m;
        }
        out[`${e.a}>${e.b}`] = { d, mx, my };
      }
      setPaths(out);
    };
    measure();
    const ro = new ResizeObserver(measure);
    if (wrap.current) ro.observe(wrap.current);
    return () => ro.disconnect();
  }, [data == null]);

  useEffect(() => {          // a new run arrived: show it and play it
    const r = runs[0];
    const key = r ? `${r.ts}|${r.coin}|${r.setup}` : null;
    if (key && key !== lastKey.current) { if (lastKey.current) { setRunIx(0); setPlay((p) => p + 1); } lastKey.current = key; }
  }, [data]);
  useEffect(() => { if (data && runs.length && play === 0) setPlay(1); }, [data == null]);

  if (loading && !data) return <div className="page"><Rows n={8} h={40} /></div>;
  const reached = PIPE.filter((p) => st[p]);
  const node = sel ? nodes[sel] : null;

  return (
    <div className="agentdesk">
      <Card title="Agent Desk" icon="desk" sub="every setup flows from the scanner to the executor; click any agent for exactly what it saw and decided"
        right={<>
          <Badge t={data?.ai_mode === "live" ? "ai" : ""} icon="ai">AI {data?.ai_mode === "live" ? "live" : "stub"}</Badge>
          <button className="btn" onClick={() => setPlay((p) => p + 1)} disabled={!run}><Icon n="play" />Replay run</button>
        </>} bodyClass="">
        <div className="graph" ref={wrap}>
          <svg className="wires3">
            <defs>
              <marker id="arr3" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z" fill="#3a4555" /></marker>
              <marker id="arr3on" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,0 L8,4 L0,8 z" fill="#4f8cff" /></marker>
            </defs>
            {EDGES.map((e) => {
              const p = paths[`${e.a}>${e.b}`];
              if (!p) return null;
              const on = PIPE.includes(e.a) && PIPE.includes(e.b) && st[e.b] && st[e.a]?.st === "pass";
              return (
                <g key={e.a + e.b} className={on ? "on" : ""}>
                  <path d={p.d} fill="none" stroke={on ? "rgba(79,140,255,.55)" : "#2b3442"} strokeWidth={on ? 1.6 : 1.2} strokeDasharray={e.loop || e.a === "news" || e.a === "levels" ? "3 4" : undefined}
                        markerEnd={`url(#${on ? "arr3on" : "arr3"})`} />
                  <text x={e.loop ? p.mx - 8 : p.mx} y={p.my - 6} textAnchor={e.loop ? "end" : "middle"} className="elabel">{e.l}</text>
                </g>
              );
            })}
          </svg>
          <AnimatePresence>
            {play > 0 && reached.slice(0, -1).map((a, i) => {
              const p = paths[`${a}>${reached[i + 1]}`];
              return p ? (
                <motion.div key={`${play}-${a}`} className="packet" style={{ offsetPath: `path('${p.d}')` } as any}
                  initial={{ offsetDistance: "0%", opacity: 0 }} animate={{ offsetDistance: "100%", opacity: [0, 1, 1, 0] }}
                  transition={{ delay: 0.3 + i * 0.55, duration: 0.6, ease: "easeInOut" }} />
              ) : null;
            })}
          </AnimatePresence>
          {Object.entries(LAYOUT).map(([id, pos]) => {
            const n = nodes[id];
            if (!n) return null;
            const s = st[id];
            const step = PIPE.indexOf(id);
            return (
              <motion.button key={`${id}-${play}`} ref={(el) => (refs.current[id] = el)} className={`gnode ${n.kind} ${sel === id ? "sel" : ""} ${s ? "s-" + s.st : ""}`}
                style={{ gridRow: pos.r, gridColumn: pos.c }} onClick={() => setSel(id)}
                animate={s && play ? { boxShadow: ["0 0 0 0 rgba(79,140,255,0)", s.st === "pass" ? "0 0 0 3px rgba(79,140,255,.35)" : s.st === "skip" ? "0 0 0 0 rgba(0,0,0,0)" : "0 0 0 3px rgba(242,84,91,.35)", "0 0 0 0 rgba(79,140,255,0)"] } : {}}
                transition={{ delay: 0.3 + Math.max(0, step) * 0.55, duration: 1.1 }}>
                <div className="gh">
                  <span className={`gk ${n.kind}`}><Icon n={n.kind === "ai" ? "ai" : id === "levels" ? "layers" : id === "news" ? "news" : id === "risk" ? "shield" : id === "scanner" ? "target" : id === "executor" ? "zap" : "terminal"} /></span>
                  <b>{n.name}</b>
                </div>
                <div className="gl2"><span>In</span>{n.input || "—"}</div>
                <div className="gl2 dec"><span>Did</span>{n.summary || "—"}</div>
                <div className="gf">
                  <span className={`gst ${n.state}`}>{n.state}</span>
                  <span className="gm" title={n.model}>{n.model ? String(n.model).replace("claude-", "").replace(/-\d.*$/, "") : ""}</span>
                  <span className="tx3">{n.last_ts ? ago(n.last_ts) : "not yet"}</span>
                </div>
                {s && <span className={`gbadge ${s.st}`} title={s.note}>{s.st === "pass" ? "✓" : s.st === "skip" ? "–" : "✕"}</span>}
              </motion.button>
            );
          })}
        </div>
        {run && (
          <div className="runstrip">
            <div className="rs-head"><CoinIcon c={run.coin} size={20} /><b>{run.coin}</b><span className="tx2">{SETUP[run.setup] || run.setup}</span>{run.direction && <Side s={run.direction} />}
              <span className="tx3">{dayTime(run.ts)}</span>
              <span style={{ marginLeft: "auto", display: "flex", gap: 6, flexWrap: "wrap" }}>{Object.entries(run.accounts).map(([a, v]: any) => (
                <Badge key={a} t={(OUT[v.outcome] || ["", ""])[1]}><i className="adot" style={{ background: ACC[a]?.[1] }} />{ACC[a]?.[0] || a}: {(OUT[v.outcome] || [v.outcome])[0]}</Badge>))}</span></div>
            <ol className="rs-steps">
              {PIPE.map((p) => {
                const s = st[p];
                return <li key={p} className={s ? s.st : "none"}><b>{nodes[p]?.name || p}</b><span>{s ? s.note : "not reached"}</span></li>;
              })}
            </ol>
          </div>
        )}
      </Card>

      <Card title="Recent runs" icon="clock" sub="click one to watch it flow" bodyClass="" className="runs-card">
        {runs.length === 0 ? <div className="body"><Empty icon="target" title="No setups yet">The scanner checks every 15 minutes. Each setup it flags appears here and plays through the graph.</Empty></div> : (
          <ul className="runlist">{runs.map((r, i) => {
            const ss = stages(r);
            const end = PIPE.filter((p) => ss[p]).slice(-1)[0];
            const last = ss[end];
            return (
              <li key={i} className={i === runIx ? "on" : ""} onClick={() => { setRunIx(i); setPlay((p) => p + 1); }}>
                <CoinIcon c={r.coin} size={22} />
                <div><b>{r.coin}</b> <span className="tx2">{SETUP[r.setup] || r.setup}</span> {r.direction && <Side s={r.direction} />}
                  <span className="tx3">{dayTime(r.ts)} · {end === "executor" && last?.st === "pass" ? "ordered" : `stopped at ${nodes[end]?.name || end}`}</span></div>
                <span className="rvbadges">{(r.reviews || []).filter((v: any) => v.verdict === "right" || v.verdict === "wrong").slice(0, 2).map((v: any, k: number) => (
                  <span key={k} className={`rvb ${v.verdict}`} title={`Reviewed a day later: ${v.stage.replace("_", " ")} was ${v.verdict} (${fmt.r(v.r)})`}>{v.verdict === "right" ? "✓ right" : "✕ wrong"}</span>))}
                  <span className={`gbadge static ${last?.st}`}>{last?.st === "pass" ? "✓" : last?.st === "skip" ? "–" : "✕"}</span></span>
              </li>
            );
          })}</ul>
        )}
      </Card>

      <AnimatePresence>
        {node && (
          <>
            <motion.div className="scrim" initial={{ opacity: 0 }} animate={{ opacity: 1 }} exit={{ opacity: 0 }} onClick={() => setSel(null)} />
            <motion.aside className="drawer" initial={{ x: 40, opacity: 0 }} animate={{ x: 0, opacity: 1 }} exit={{ x: 40, opacity: 0 }} transition={{ duration: 0.22 }}>
              <div className="dh"><span className={`gk ${node.kind}`}><Icon n={node.kind === "ai" ? "ai" : "terminal"} width={14} height={14} /></span><b>{node.name}</b><span className="tx3 num">{node.model}</span>
                <span className={`gst ${node.state}`} style={{ marginLeft: "auto" }}>{node.state}</span>
                <button className="btn ghost icon" onClick={() => setSel(null)} title="Close (Esc)"><Icon n="x" /></button></div>
              <div className="db">
                {node.input && <div className="gl2" style={{ marginBottom: 12 }}><span>Input</span>{node.input}</div>}
                {node.id === "levels" ? <LevelsDetail o={node.output} /> : <NodeDetail n={node} />}
              </div>
            </motion.aside>
          </>
        )}
      </AnimatePresence>
    </div>
  );
}

function LevelsDetail({ o }: { o: any }) {
  if (!o) return <Empty title="No levels yet">They're computed when the next brief is built.</Empty>;
  const row = (x: any, k: string) => <div key={k + x.price} className={`lv ${k}`}><span className="num">{x.price}</span><span className="dots">{[1, 2, 3].map((i) => <i key={i} className={i <= x.strength ? "on" : ""} />)}</span>
    <span className="tx3">{x.touches} turns{x.volume_zone ? " · busy zone" : ""}</span><span className="num tx2">{x.distance_atr_1h} ATR</span></div>;
  const r = o.range_now;
  return (
    <div style={{ display: "grid", gap: 12 }}>
      <p className="tx2" style={{ margin: 0 }}>The latest levels the AI was given, in the brief for the most recent setup.</p>
      <div className="lvs">{(o.resistance || []).slice().reverse().map((x: any) => row(x, "res"))}{(o.support || []).map((x: any) => row(x, "sup"))}</div>
      {r && <Tip body={r.why_not?.join("; ") || "Both edges tested at least twice with low trend strength."}><div className="tx2">Range check ({r.hours}h): {r.bottom} – {r.top} · {r.confirmed ? "confirmed range" : "not a confirmed range"}</div></Tip>}
    </div>
  );
}
