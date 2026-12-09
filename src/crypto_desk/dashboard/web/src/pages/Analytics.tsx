import { acctName } from "../lib/format";
import { ACCT_COLORS } from "../lib/format";
import { useMemo, useState } from "react";
import { Heat, Lines, RHist } from "../components/charts";
import { Empty, Panel, Seg, Skel } from "../components/ui";
import { usePoll } from "../lib/api";
import { cls, money, n2, pct, signed } from "../lib/format";

type Period = "1d" | "1w" | "1m" | "all";

export default function Analytics({ ov }: { ov: any }) {
  const [period, setPeriod] = useState<Period>("all");
  const { data: an } = usePoll<any>(`/api/analytics?period=${period}`, 30000);
  const colors: Record<string, string> = { ...ACCT_COLORS, ...Object.fromEntries((ov?.accounts || []).map((a: any) => [a.id, a.color])) };
  const eq = useMemo(() => !an ? [] : (["id_plain", "id_ai", "id_aggr", "hold_btc"] as const).filter((k) => an.equity[k])
    .map((k) => ({ id: k, color: k === "hold_btc" ? "#6d7480" : colors[k], data: an.equity[k], dashed: k === "hold_btc" })), [an, ov]);
  const dd = useMemo(() => !an ? [] : (["id_plain", "id_ai", "id_aggr", "hold_btc"] as const).filter((k) => an.drawdown[k])
    .map((k) => ({ id: k, color: k === "hold_btc" ? "#6d7480" : colors[k], data: an.drawdown[k], area: k !== "hold_btc", dashed: k === "hold_btc" })), [an, ov]);
  if (!an) return <div className="page"><Skel h={280} /></div>;
  const P = an.accounts.id_plain || {}, A = an.accounts.id_ai || {}, G = an.accounts.id_aggr || {};
  const btcRet = an.equity.hold_btc?.length ? an.equity.hold_btc[an.equity.hold_btc.length - 1][1] : null;
  const rows: [string, string, (x: any) => string, number][] = [
    ["Closed trades", "trades", (x) => String(x ?? 0), 0], ["Net P/L (USD)", "net", (x) => signed(x), 1], ["Win rate", "win_rate", (x) => x == null ? "—" : n2.format(x) + "%", 1],
    ["Average R", "avg_r", (x) => x == null ? "—" : signed(x) + "R", 1], ["Profit factor", "profit_factor", (x) => x == null ? "—" : n2.format(x), 1],
    ["Fees", "fees", (x) => "$" + money(x), -1], ["Funding", "funding", (x) => "$" + money(x), -1],
    ["Best trade", "best", (x) => signed(x), 1], ["Worst trade", "worst", (x) => signed(x), 1]];
  return (
    <div className="page">
      <div className="sect"><h2>Rules vs AI vs holding BTC</h2><span className="hint">intraday accounts, net of fees and funding</span>
        <div style={{ marginLeft: "auto" }}><Seg value={period} options={[["1d", "1D"], ["1w", "1W"], ["1m", "1M"], ["all", "All"]]} onChange={setPeriod} /></div></div>
      <div className="grid">
        <Panel className="c5" label="Scoreboard">
          <table><thead><tr><th></th><th className="r"><span className="sw" style={{ background: colors.id_plain, marginRight: 6 }} />Rules</th>
            <th className="r"><span className="sw" style={{ background: colors.id_ai, marginRight: 6 }} />AI</th><th className="r"><span className="sw" style={{ background: colors.id_aggr, marginRight: 6 }} />AI 3%</th></tr></thead>
            <tbody>{rows.map(([l, k, f, better]) => {
              const delta = better && A[k] != null && P[k] != null ? (A[k] - P[k]) * better : null;
              return <tr key={k}><td className="t2">{l}</td><td className="r">{f(P[k])}</td>
                <td className="r">{f(A[k])}{delta ? <span className={cls(delta)} style={{ marginLeft: 6, fontSize: 10 }}>{delta > 0 ? "▲" : "▼"}</span> : null}</td>
                <td className="r">{f(G[k])}</td></tr>;
            })}
              <tr><td className="t2">Hold BTC, same period</td><td className="r" colSpan={3}><span className={cls(btcRet)}>{pct(btcRet)}</span></td></tr></tbody></table>
          {!P.trades && !A.trades && <div className="sub" style={{ marginTop: 12 }}>No closed trades in this period yet. The verdict needs ~50 trades per account.</div>}
        </Panel>
        <Panel className="c7" label="Equity · % return" hint="dashed: hold BTC">
          <Lines lines={eq} height={200} format={(v) => pct(v)} />
          <div className="label" style={{ margin: "12px 0 6px" }}>Drawdown · underwater</div>
          <Lines lines={dd} height={110} format={(v) => pct(v)} />
        </Panel>
        <Panel className="c6" label="Result per trade · R multiples" hint="1R = the amount risked on the trade" right={
          <div className="legend"><span className="chip"><span className="sw" style={{ background: colors.id_plain }} />Rules</span><span className="chip"><span className="sw" style={{ background: colors.id_ai }} />AI</span></div>}>
          {an.r_values.id_plain?.length || an.r_values.id_ai?.length ? <RHist a={an.r_values.id_plain || []} b={an.r_values.id_ai || []} colors={[colors.id_plain, colors.id_ai]} />
            : <Empty title="No closed trades yet" />}
        </Panel>
        <Panel className="c6" label="Daily P/L calendar" hint="last 16 weeks · green up, red down">
          {(["id_plain", "id_ai", "id_aggr"] as const).map((k) => (
            <div key={k} style={{ marginBottom: 12 }}>
              <div style={{ display: "flex", alignItems: "center", gap: 8, marginBottom: 6 }} className="t2"><span className="sw" style={{ background: colors[k] }} />{acctName(k)}
                <span className="sub" style={{ marginLeft: "auto" }}>{Object.keys(an.daily[k] || {}).length} trading days</span></div>
              <Heat daily={an.daily[k] || {}} />
            </div>
          ))}
        </Panel>
      </div>
    </div>
  );
}
