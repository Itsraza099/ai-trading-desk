import { acctName } from "../lib/format";
import { useEffect, useMemo, useState } from "react";
import { BriefView } from "../components/brief";
import { Candles, Marker, PLine } from "../components/charts";
import { Empty, Panel, Side, Skel } from "../components/ui";
import { api, usePoll } from "../lib/api";
import { cls, dLondon, px, SETUP, signed, tLondon } from "../lib/format";

export default function Replay({ tradeId, setTradeId }: { tradeId: string | null; setTradeId: (id: string | null) => void }) {
  const { data: trades } = usePoll<any[]>("/api/trades", 60000);
  const [d, setD] = useState<any>(null);
  const [candles, setCandles] = useState<number[][]>([]);
  const [step, setStep] = useState(0);
  const [playing, setPlaying] = useState(false);
  const id = tradeId || (trades?.[0] ? String(trades[0].id) : null);

  useEffect(() => {
    if (!id) return;
    setD(null); setCandles([]); setStep(0); setPlaying(false);
    api(`/api/trade/${id}`).then(async (t: any) => {
      setD(t);
      const c = await api<any>(`/api/candles?coin=${t.coin}&tf=15m&since=${t.window[0]}&until=${t.window[1]}`);
      setCandles(c.candles || []);
      const openIdx = (c.candles || []).findIndex((x: number[]) => x[0] >= t.trade.opened_ts);
      setStep(Math.max(8, openIdx));
    }).catch(() => setD({ error: true }));
  }, [id]);

  useEffect(() => {
    if (!playing) return;
    const t = setInterval(() => setStep((s) => { if (s >= candles.length) { setPlaying(false); return s; } return s + 1; }), 220);
    return () => clearInterval(t);
  }, [playing, candles.length]);

  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if ((e.target as HTMLElement)?.tagName === "INPUT") return;
      if (e.key === " ") { e.preventDefault(); setPlaying((p) => !p); }
      if (e.key === "ArrowRight") setStep((s) => Math.min(candles.length, s + 1));
      if (e.key === "ArrowLeft") setStep((s) => Math.max(1, s - 1));
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [candles.length]);

  const shown = candles.slice(0, Math.max(1, step));
  const nowTs = shown.length ? shown[shown.length - 1][0] + 900_000 : 0;
  const t = d?.trade;
  const { markers, lines } = useMemo(() => {
    const m: Marker[] = [], l: PLine[] = [];
    if (!t) return { markers: m, lines: l };
    const long = t.side === "long";
    if (nowTs >= t.opened_ts) {
      m.push({ time: Math.floor(t.opened_ts / 1000 / 900) * 900, position: long ? "belowBar" : "aboveBar", color: long ? "#3bb67f" : "#e5544c", shape: long ? "arrowUp" : "arrowDown", text: "entry" });
      l.push({ price: t.entry, color: "#aab0b9", title: "entry" });
      if (!t.closed_ts || nowTs < t.closed_ts) {
        l.push({ price: t.stop, color: "#e5544c", title: "stop", style: "dashed" });
        if (d.tp1) l.push({ price: d.tp1, color: "#3bb67f", title: "first target", style: "dashed" });
      }
    }
    if (t.closed_ts && nowTs >= t.closed_ts)
      m.push({ time: Math.floor(t.closed_ts / 1000 / 900) * 900, position: long ? "aboveBar" : "belowBar", color: t.net_pnl >= 0 ? "#3bb67f" : "#e5544c", shape: "circle", text: `exit ${signed(t.net_pnl)}` });
    for (const c of d.calls || []) if (c.ts <= nowTs)
      m.push({ time: Math.floor(c.ts / 1000 / 900) * 900, position: "aboveBar", color: "#d9a44a", shape: "square", text: c.agent });
    return { markers: m, lines: l };
  }, [d, nowTs]);

  return (
    <div className="page">
      <div className="grid">
        <Panel className="c3" label="Trades">
          {!trades ? <Skel h={300} /> : !trades.length ? <Empty title="No trades yet">Every trade, from both intraday accounts, will be replayable here.</Empty> :
            <div style={{ maxHeight: "70vh", overflowY: "auto", margin: "0 -8px" }}>
              {trades.map((x) => (
                <button key={x.id} onClick={() => setTradeId(String(x.id))} className={`navi ${String(x.id) === id ? "on" : ""}`} style={{ width: "100%", flexDirection: "column", alignItems: "stretch", gap: 2 }}>
                  <span style={{ display: "flex", gap: 8, alignItems: "center" }}><span className="num">#{x.id}</span><b className="num">{x.coin}</b><Side side={x.side} />
                    <span className={`num ${cls(x.pnl)}`} style={{ marginLeft: "auto" }}>{x.pnl == null ? "open" : signed(x.pnl)}</span></span>
                  <span className="sub" style={{ textAlign: "left" }}>{SETUP[x.setup] || x.setup} · {acctName(x.account)} · {dLondon(x.opened)}</span>
                </button>))}
            </div>}
        </Panel>
        <div className="c9" style={{ display: "grid", gap: 12 }}>
          <div className="panel" style={{ padding: 8 }}>
            {!id ? <Empty title="Nothing to replay yet" /> : !candles.length ? <Skel h={460} /> :
              <Candles candles={shown} markers={markers} lines={lines} height={460} fitKey={`${id}`} />}
            {candles.length > 0 && (
              <div className="player" style={{ padding: "10px 8px 4px" }}>
                <button className="pbtn" onClick={() => setPlaying((p) => !p)} title="Play / pause (space)">
                  {playing ? <svg width="12" height="12"><rect x="2" y="1" width="3" height="10" fill="currentColor" /><rect x="7" y="1" width="3" height="10" fill="currentColor" /></svg>
                    : <svg width="12" height="12"><path d="M3 1v10l8-5z" fill="currentColor" /></svg>}
                </button>
                <input type="range" min={1} max={candles.length} value={step} onChange={(e) => setStep(+e.target.value)} />
                <span className="num t2" style={{ minWidth: 110, textAlign: "right" }}>{tLondon(nowTs, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" })}</span>
                <span className="hint">space · ← →</span>
              </div>)}
          </div>
          {t && (
            <div className="grid">
              <Panel className="c6" label={`Trade #${t.id}`}>
                <dl className="kvs">
                  <dt>Account</dt><dd>{acctName(t.account)}</dd><dt>Setup</dt><dd>{SETUP[t.playbook] || t.playbook} · {t.side}</dd>
                  <dt>Entry / stop / first target</dt><dd>{px(t.entry)} / {px(t.stop)} / {px(d.tp1)}</dd><dt>Size</dt><dd>{t.qty} @ {t.leverage}×</dd>
                  <dt>Exit</dt><dd>{t.exit_price ? `${px(t.exit_price)} · ${t.exit_reason}` : "open"}</dd>
                  <dt>Result</dt><dd className={cls(t.net_pnl)}>{signed(t.net_pnl)} USD</dd></dl>
                <div className="label" style={{ margin: "16px 0 8px" }}>AI calls on this coin around the trade</div>
                {d.calls?.length ? <div className="calls">{d.calls.map((c: any, i: number) => (
                  <div key={i} className={`call ${c.ts <= nowTs ? "on" : ""}`}><div className="num" style={{ fontSize: 11.5 }}>{tLondon(c.ts)} · <b>{c.agent}</b> · {c.verdict}</div>
                    <div className="t2" style={{ fontSize: 12 }}>{c.text}</div></div>))}</div>
                  : <div className="sub">{t.account !== "id_plain" ? "No AI calls recorded for this trade." : "Rules-only account: no AI involved."}</div>}
              </Panel>
              <Panel className="c6" label="Market brief at entry">{d.brief ? <BriefView b={d.brief} compact /> : <div className="sub">No brief stored for this trade.</div>}</Panel>
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
