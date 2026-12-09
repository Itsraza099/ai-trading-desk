// v3 Results: the main comparison (rules vs AI vs AI 3% vs holding BTC), then the experimental Range account on its own.
import { useMemo, useState } from "react";
import { Heat, Lines, RHist } from "../components/charts";
import { usePoll } from "../lib/api";
import { ACC } from "./AgentDesk";
import { Badge, Card, Empty, fmt, Gl, Rows, Seg, tone } from "./ui";

type Period = "1d" | "1w" | "1m" | "all";
const MAIN = ["id_plain", "id_ai", "id_aggr"] as const;
const NAME: Record<string, string> = { id_plain: "Rules only", id_ai: "With AI", id_aggr: "AI · 3% risk", id_range: "Range (AI)", hold_btc: "Hold BTC" };
const COL: Record<string, string> = { ...Object.fromEntries(Object.entries(ACC).map(([k, v]) => [k, v[1]])), hold_btc: "#6b7686" };
const VERDICT_N = 50;

export default function Results() {
  const [period, setPeriod] = useState<Period>("all");
  const { data: an } = usePoll<any>(`/api/analytics?period=${period}`, 30000);
  const line = (k: string, area = false) => ({ id: k, color: COL[k], data: (area ? an.drawdown : an.equity)[k], dashed: k === "hold_btc", area: area && k !== "hold_btc" });
  const eq = useMemo(() => (an ? [...MAIN, "hold_btc"].filter((k) => an.equity[k]?.length).map((k) => line(k)) : []), [an]);
  const dd = useMemo(() => (an ? [...MAIN, "hold_btc"].filter((k) => an.drawdown[k]?.length).map((k) => line(k, true)) : []), [an]);
  const rng = useMemo(() => (an?.equity.id_range?.length ? [line("id_range"), ...(an.equity.hold_btc?.length ? [line("hold_btc")] : [])] : []), [an]);
  if (!an) return <div className="v3page"><Card><Rows n={10} h={26} /></Card></div>;
  const ret = (k: string) => { const s = an.equity[k]; return s?.length ? s[s.length - 1][1] : null; };
  const A = an.accounts;
  const rows: [string, string, (x: any) => string, number, string?][] = [
    ["Closed trades", "trades", (x) => fmt.n(x ?? 0), 0], ["Net P/L", "net", (x) => fmt.sUsd(x), 1],
    ["Win rate", "win_rate", (x) => (x == null ? "—" : `${x}%`), 1], ["Average R", "avg_r", (x) => fmt.r(x), 1, "R"],
    ["Profit factor", "profit_factor", (x) => (x == null ? "—" : fmt.n(x, 2)), 1, "pf"], ["Fees paid", "fees", (x) => fmt.usd(x), -1],
    ["Funding paid", "funding", (x) => fmt.usd(x), -1], ["Best trade", "best", (x) => fmt.sUsd(x), 1], ["Worst trade", "worst", (x) => fmt.sUsd(x), 1],
  ];
  const R = A.id_range || {};
  const minTrades = Math.min(...MAIN.slice(0, 2).map((k) => A[k]?.trades || 0));

  return (
    <div className="v3page results">
      <div className="res-head">
        <div><h2>Rules vs AI vs holding BTC</h2><span className="tx3">Paper accounts, net of fees and funding. Same setups, same risk; only the AI review differs.</span></div>
        <Seg value={period} onChange={setPeriod} label="Period" options={[{ v: "1d", l: "1D" }, { v: "1w", l: "1W" }, { v: "1m", l: "1M" }, { v: "all", l: "All" }]} />
      </div>

      <div className="acct-cards">
        {MAIN.map((k) => { const x = A[k] || {}; const d = k !== "id_plain" && x.trades && A.id_plain?.trades ? x.net - A.id_plain.net : null; return (
          <div key={k} className="acard" style={{ borderTopColor: COL[k] }}>
            <div className="ah"><i className="adot" style={{ background: COL[k] }} />{NAME[k]}</div>
            <b className={`num big2 ${tone(x.net)}`}>{fmt.sUsd(x.net)}</b>
            <div className="tx3 num">{x.trades ? <>{fmt.pct(ret(k))} · {x.trades} trades</> : "No closed trades yet"}{d != null && <> · <span className={tone(d)}>{fmt.sUsd(d)} vs rules</span></>}</div>
            <div className="amini"><span>Win <b className="num">{x.win_rate == null ? "—" : x.win_rate + "%"}</b></span><span>Avg <b className={`num ${tone(x.avg_r)}`}>{fmt.r(x.avg_r)}</b></span><span>PF <b className="num">{x.profit_factor ?? "—"}</b></span></div>
          </div>); })}
        <div className="acard" style={{ borderTopColor: COL.hold_btc }}>
          <div className="ah"><i className="adot" style={{ background: COL.hold_btc }} />Hold BTC</div>
          <b className={`num big2 ${tone(ret("hold_btc"))}`}>{fmt.pct(ret("hold_btc"))}</b>
          <div className="tx3">Buying BTC at the start of the period and doing nothing. The bar to beat.</div>
        </div>
      </div>

      <Card className="verdict" bodyClass="body">
        <div className="vrow"><span className="tx2">Enough trades for a verdict?</span>
          <span className="meter3 wide"><i style={{ width: `${Math.min(100, (100 * minTrades) / VERDICT_N)}%` }} /></span>
          <b className="num">{minTrades} / {VERDICT_N}</b>
          <span className="tx3">{minTrades >= VERDICT_N ? "Enough closed trades on both main accounts to compare them fairly." : "Until both main accounts have about 50 closed trades, differences between them are mostly luck."}</span></div>
      </Card>

      <div className="res-grid">
        <Card title="Equity" icon="results" sub="% return in the period · dashed: hold BTC" bodyClass="body">
          {eq.length ? <Lines lines={eq} height={230} format={(v) => fmt.pct(v)} /> : <Empty title="No equity history yet" />}
          <div className="sublabel">Drawdown · how far below the high</div>
          {dd.length ? <Lines lines={dd} height={110} format={(v) => fmt.pct(v)} /> : null}
        </Card>
        <Card title="Scoreboard" icon="target" bodyClass="">
          <table className="t3"><thead><tr><th></th>{MAIN.map((k) => <th key={k} className="r"><i className="adot" style={{ background: COL[k], marginRight: 5 }} />{ACC[k][0]}</th>)}</tr></thead>
            <tbody>{rows.map(([l, k, f, better, g]) => (
              <tr key={k}><td className="tx2">{g ? <Gl k={g === "pf" ? "profit_factor" : g}>{l}</Gl> : l}</td>
                {MAIN.map((a) => { const v = A[a]?.[k]; const p = A.id_plain?.[k];
                  const up = a !== "id_plain" && better && A[a]?.trades && A.id_plain?.trades && v != null && p != null && v !== p ? (v - p) * better > 0 : null; return (
                  <td key={a} className="r num">{A[a]?.trades || k === "trades" ? f(v) : "—"}{up != null && <span className={up ? "up" : "dn"} style={{ marginLeft: 5, fontSize: 9 }}>{up ? "▲" : "▼"}</span>}</td>); })}</tr>))}
              <tr><td className="tx2">Hold BTC, same period</td><td className={`r num ${tone(ret("hold_btc"))}`} colSpan={3}>{fmt.pct(ret("hold_btc"))}</td></tr></tbody></table>
        </Card>
        <Card title="Result per trade" icon="layers" sub="R multiples · 1R = the amount risked" right={<span className="legend3"><i className="adot" style={{ background: COL.id_plain }} />Rules <i className="adot" style={{ background: COL.id_ai }} />AI</span>}>
          {an.r_values.id_plain?.length || an.r_values.id_ai?.length ? <RHist a={an.r_values.id_plain || []} b={an.r_values.id_ai || []} colors={[COL.id_plain, COL.id_ai]} /> : <Empty title="No closed trades yet" />}
        </Card>
        <Card title="Daily P/L" icon="clock" sub="last 16 weeks · green up, red down">
          {MAIN.map((k) => (
            <div key={k} className="heatrow"><div className="tx2"><i className="adot" style={{ background: COL[k] }} /> {NAME[k]}<span className="tx3">{Object.keys(an.daily[k] || {}).length} trading days</span></div>
              <Heat daily={an.daily[k] || {}} /></div>))}
        </Card>
      </div>

      <section className="exp-zone">
        <div className="res-head">
          <div><h2>Range (AI) <Badge t="exp">EXPERIMENTAL</Badge></h2>
            <span className="tx3">Trades bounces between support and resistance, only when the AI approves. The rules-only version lost money in the 2020–2026 test, so this runs on its own paper account and never counts toward the comparison above.</span></div>
        </div>
        <div className="exp-grid">
          <div className="acard" style={{ borderTopColor: COL.id_range }}>
            <div className="ah"><i className="adot" style={{ background: COL.id_range }} />Range (AI)</div>
            <b className={`num big2 ${tone(R.net)}`}>{fmt.sUsd(R.net)}</b>
            <div className="tx3 num">{R.trades ? <>{fmt.pct(ret("id_range"))} · {R.trades} trades</> : "No closed trades yet"}</div>
            <div className="amini"><span>Win <b className="num">{R.win_rate == null ? "—" : R.win_rate + "%"}</b></span><span>Avg <b className={`num ${tone(R.avg_r)}`}>{fmt.r(R.avg_r)}</b></span><span>PF <b className="num">{R.profit_factor ?? "—"}</b></span></div>
            <div className="amini"><span>Fees <b className="num">{fmt.usd(R.fees)}</b></span><span>Best <b className="num up">{fmt.sUsd(R.best)}</b></span><span>Worst <b className="num dn">{fmt.sUsd(R.worst)}</b></span></div>
          </div>
          <Card title="Range account equity" icon="range" sub="% return · dashed: hold BTC" bodyClass="body">
            {rng.length ? <Lines lines={rng} height={180} format={(v) => fmt.pct(v)} /> : <Empty icon="range" title="No range trades yet">It only trades when a strong level holds, there is room to the opposite level and the AI agrees, so expect a few a week at most.</Empty>}
          </Card>
        </div>
      </section>
    </div>
  );
}
