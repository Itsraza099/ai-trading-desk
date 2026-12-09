import { useState } from "react";
import { Empty, Lightbox, Seg, Side, Skel } from "../components/ui";
import { usePoll } from "../lib/api";
import { cls, dLondon, money, pct, px, SETUP, signed, tLondon } from "../lib/format";

type F = "all" | "veto" | "approve" | "daily";

function TradeLine({ t, label }: { t: any; label: string }) {
  if (!t) return null;
  return (
    <div style={{ marginTop: 10 }}>
      <div className="sub">{label}</div>
      {t.status !== "closed" ? <div className="t2">Position open</div> :
        <><div className={`num ${cls(t.pnl)}`} style={{ fontSize: 20, letterSpacing: "-.03em" }}>{signed(t.pnl)}</div>
          <div className="sub num">{t.r != null ? signed(t.r) + "R · " : ""}{t.reason}</div></>}
    </div>
  );
}

export default function Decisions() {
  const { data, loading } = usePoll<any[]>("/api/decisions?limit=80", 30000);
  const [f, setF] = useState<F>("all");
  const [img, setImg] = useState<string | null>(null);
  if (loading && !data) return <div className="page"><Skel h={160} /><div style={{ height: 12 }} /><Skel h={160} /></div>;
  const list = (data || []).filter((c) => f === "all" || (f === "daily" ? c.kind === "daily_ai" :
    c.kind === "intraday" && c.ai && (f === "veto" ? c.ai.verdict === "veto" : c.ai.verdict !== "veto")));
  return (
    <div className="page">
      <div style={{ display: "flex", alignItems: "center", gap: 12, marginBottom: 12 }}>
        <Seg value={f} options={[["all", "All"], ["veto", "AI vetoed"], ["approve", "AI approved"], ["daily", "Daily AI"]]} onChange={setF} />
        <span className="hint" style={{ marginLeft: "auto" }}>{list.length} of {data?.length ?? 0}</span>
      </div>
      {!list.length ? <Empty title="No decisions yet">The scanner checks BTC, ETH and SOL every 15 minutes. Each setup shows up here with the rules' plan, the AI's verdict and what happened next.</Empty> :
        <div style={{ display: "grid", gap: 12 }}>
          {list.map((c, i) => {
            const ai = c.ai, plain = c.plain;
            const v = ai?.verdict === "veto" ? "veto" : "approve";
            return (
              <article className="dcard" key={i}>
                <div>
                  <div className="num t2" style={{ fontSize: 12 }}>{dLondon(c.ts)}</div>
                  <div className="num" style={{ fontSize: 20, fontWeight: 600, margin: "6px 0 2px", letterSpacing: "-.02em" }}>{c.coin}</div>
                  <div className="t2">{SETUP[c.setup] || c.setup}</div>
                  <div style={{ marginTop: 8 }}><Side side={c.direction} /></div>
                  {c.price && <div className="sub num" style={{ marginTop: 8 }}>@ {px(c.price)}</div>}
                </div>
                <div>
                  <h4><span className="label">Rules</span></h4>
                  {(c.reasons || []).map((r: string, j: number) => <p key={j}>{r}</p>)}
                  {plain ? <dl className="kvs" style={{ marginTop: 8 }}>
                    <dt>Action</dt><dd>{plain.outcome === "ordered" ? "limit order" : String(plain.outcome).replace("_", " ")}</dd>
                    <dt>Entry</dt><dd>{px(plain.limit)}</dd><dt>Stop</dt><dd className="neg">{px(plain.stop)}</dd>
                    <dt>Target</dt><dd className="pos">{px(plain.tp1)}</dd>
                    {plain.lev && <><dt>Risk</dt><dd>${money(plain.risk_usd)} · {plain.lev}×</dd></>}</dl>
                    : c.kind === "daily_ai" ? <p className="mut">Daily benchmark account</p> : null}
                </div>
                <div>
                  <h4><span className="label">AI analyst</span>{ai && <span className={`chipv ${v === "veto" ? "acc" : "pos"}`}>{v === "veto" ? "Vetoed" : ai.decision === "tighten_stop" ? "Approved · tighter stop" : "Approved"}</span>}</h4>
                  {!ai ? <p className="mut">No AI review recorded.</p> : <>
                    <p style={{ color: "var(--text)" }}>{ai.reasons}</p>
                    {ai.chart_read && <details><summary>Full chart reading</summary><dl>
                      {Object.entries(ai.chart_read).filter(([, x]) => x).map(([k, x]) => <div key={k}><dt>{k.replace("_", " ")}</dt><dd>{String(x)}</dd></div>)}</dl></details>}
                    {ai.chart && <img className="thumb" src={`/charts/${encodeURIComponent(ai.chart)}`} loading="lazy" alt="Chart the AI saw" onClick={(e) => setImg((e.target as HTMLImageElement).src)} />}
                  </>}
                </div>
                <div>
                  <h4><span className="label">Outcome</span></h4>
                  {ai?.scored ? <><div className="sub">24h later, trade's direction</div><div className={`num ${cls(ai.move_pct)}`} style={{ fontSize: 16 }}>{pct(ai.move_pct)}</div>
                    <div className="sub">{ai.correct == null ? "no claim" : ai.correct ? "AI call was right" : "AI call was wrong"}</div></>
                    : ai ? <div className="sub">Scored 24h after {tLondon(c.ts)}</div> : null}
                  <TradeLine t={plain?.trade} label="Rules trade" />
                  {c.ai_trade?.outcome === "ordered" && <TradeLine t={c.ai_trade?.trade} label="AI-account trade" />}
                </div>
              </article>
            );
          })}
        </div>}
      <Lightbox src={img} onClose={() => setImg(null)} />
    </div>
  );
}
