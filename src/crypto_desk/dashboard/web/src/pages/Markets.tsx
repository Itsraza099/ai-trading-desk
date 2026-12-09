import { acctName, acctShort } from "../lib/format";
import { useMemo, useState } from "react";
import { BriefView } from "../components/brief";
import { Candles, Marker, PLine } from "../components/charts";
import { Empty, Panel, Seg, Skel } from "../components/ui";
import { api, usePoll } from "../lib/api";
import { dLondon, pct, px, SETUP, signed } from "../lib/format";

const TF_S: Record<string, number> = { "15m": 900, "1h": 3600, "4h": 14400, "1d": 86400 };

export default function Markets({ coins, coin, setCoin, markets }: { coins: string[]; coin: string; setCoin: (c: string) => void; markets: any }) {
  const [tf, setTf] = useState<"15m" | "1h" | "4h" | "1d">("15m");
  const [acct, setAcct] = useState<"all" | "id_plain" | "id_ai" | "id_aggr">("all");
  const [ghosts, setGhosts] = useState(true);
  const { data: d, error } = usePoll<any>(`/api/chart?coin=${coin}&tf=${tf}`, 30000);
  const step = TF_S[tf];
  const keep = (a: string) => acct === "all" || a === acct;
  const { markers, lines } = useMemo(() => {
    const m: Marker[] = [], l: PLine[] = [];
    if (!d?.candles?.length) return { markers: m, lines: l };
    const last = d.candles[d.candles.length - 1][0] / 1000;
    const snap = (ms: number) => Math.floor(ms / 1000 / step) * step;
    const inR = (t: number) => t <= last + step;  // older markers show once scrolled back to
    for (const x of d.markers || []) {
      if (!keep(x.account) || !x.ts || !inR(snap(x.ts))) continue;
      const long = x.side === "long", tag = acctShort(x.account);
      if (x.kind === "entry") m.push({ time: snap(x.ts), position: long ? "belowBar" : "aboveBar", color: long ? "#3bb67f" : "#e5544c", shape: long ? "arrowUp" : "arrowDown", text: tag });
      else m.push({ time: snap(x.ts), position: long ? "aboveBar" : "belowBar", color: x.pnl >= 0 ? "#3bb67f" : "#e5544c", shape: "circle", text: `${tag} ${signed(x.pnl)}` });
    }
    if (ghosts) for (const g of d.ghosts || []) if (inR(snap(g.ts)))
      m.push({ time: snap(g.ts), position: g.direction === "long" ? "belowBar" : "aboveBar", color: "#d9a44a", shape: "circle",
               text: `AI veto · ${g.plain_pnl == null ? "open" : "rules " + signed(g.plain_pnl)}` });
    for (const x of d.lines || []) if (keep(x.account)) {
      const specs: Record<string, any[]> = { stop: ["#e5544c", "dashed", "stop"], target: ["#3bb67f", "dashed", "target"], entry: ["#aab0b9", "solid", "entry"], order: ["#d9a44a", "dotted", "limit"] };
      const spec = specs[String(x.kind)];
      if (!spec) continue;
      l.push({ price: x.price, color: spec[0], style: spec[1], title: `${acctShort(x.account)} ${spec[2]}` });
    }
    return { markers: m, lines: l };
  }, [d, acct, ghosts, tf]);
  const b = markets?.[coin];
  return (
    <div className="page">
      <div style={{ display: "flex", gap: 10, alignItems: "center", flexWrap: "wrap", marginBottom: 12 }}>
        <Seg value={coin} options={coins.map((c) => [c, c] as [string, string])} onChange={setCoin} />
        <Seg value={tf} options={[["15m", "15m"], ["1h", "1h"], ["4h", "4h"], ["1d", "1D"]]} onChange={setTf} />
        <Seg value={acct} options={[["all", "All"], ["id_plain", "Rules"], ["id_ai", "AI"], ["id_aggr", "AI 3%"]]} onChange={setAcct} />
        <button className={`chip ${ghosts ? "" : "off"}`} onClick={() => setGhosts(!ghosts)}><span className="sw" style={{ background: "var(--accent)" }} />AI vetoes as ghosts</button>
        <div style={{ marginLeft: "auto" }} className="num t2">{b?.last ? <>{coin} {px(b.last)} <span className={b.change_24h_pct >= 0 ? "pos" : "neg"}>{pct(b.change_24h_pct)}</span> 24h</> : null}</div>
      </div>
      <div className="grid">
        <div className="c8" style={{ display: "grid", gap: 12 }}>
          <div className="panel" style={{ padding: 8 }}>
            {d?.candles?.length ? <Candles candles={d.candles} markers={markers} lines={lines} height="min(64vh, 620px)" fitKey={`${coin}${tf}`}
              loadOlder={(before) => api<any>(`/api/history?coin=${coin}&tf=${tf}&before=${before}&limit=1000`)} />
              : error || d?.error ? <Empty title="Couldn't load candles">{d?.error || error}. Retrying every 30s.</Empty> : <Skel h={560} />}
          </div>
          <Panel label={`On the ${coin} chart`}>
            {(() => {
              const exits = (d?.markers || []).filter((m: any) => m.kind === "exit" && keep(m.account)).slice(-6).reverse();
              const gs = ghosts ? (d?.ghosts || []).slice(0, 6) : [];
              if (!exits.length && !gs.length) return <Empty title={`Nothing on ${coin} yet`}>Entries, exits, open stops and AI vetoes appear here and on the chart.</Empty>;
              return <table><thead><tr><th>When</th><th>What</th><th>Account</th><th className="r">Result</th></tr></thead><tbody>
                {exits.map((m: any, i: number) => <tr key={`e${i}`}><td className="num mut">{dLondon(m.ts)}</td><td><span className={`side ${m.side}`}>{m.side.toUpperCase()}</span> closed · {m.reason}</td>
                  <td>{acctName(m.account)}</td><td className={`r ${m.pnl >= 0 ? "pos" : "neg"}`}>{signed(m.pnl)}</td></tr>)}
                {gs.map((g: any, i: number) => <tr key={`g${i}`}><td className="num mut">{dLondon(g.ts)}</td><td><span className="chipv acc">AI veto</span> {SETUP[g.setup] || g.setup} {g.direction}</td>
                  <td>AI</td><td className={`r ${g.plain_pnl == null ? "mut" : g.plain_pnl >= 0 ? "neg" : "pos"}`}>{g.plain_pnl == null ? "—" : `rules ${signed(g.plain_pnl)}`}</td></tr>)}
              </tbody></table>;
            })()}
          </Panel>
        </div>
        <Panel className="c4" label={`${coin} market brief`} hint="same data the agents see · 60s">
          {b ? (b.error ? <Empty title="Brief unavailable">{b.error}</Empty> : <BriefView b={b} compact />) : <Skel h={480} />}
        </Panel>
      </div>
    </div>
  );
}
