// v3 Trades: every paper trade (filterable) with its full story, plus every setup the scanner flagged and where it stopped.
import { useEffect, useMemo, useState } from "react";
import { Candles, Marker, PLine } from "../components/charts";
import { api, usePoll } from "../lib/api";
import { ACC, OUT, PIPE, SETUP, stages } from "./AgentDesk";
import { Badge, Card, CoinIcon, dayTime, Empty, fmt, Gl, Icon, Rows, Seg, Side, Tabs, tone } from "./ui";

const REASON: Record<string, string> = {
  stop: "Stopped out", target: "Hit the target", trail: "Trailing stop", time: "Max hold time", manager: "AI manager exit",
  news: "Closed on news", range_break: "Range broke", breakeven: "Stopped at breakeven", tp: "Hit the target", manual: "Closed",
};
const AGENT: Record<string, string> = { analyst: "Chart Analyst", challenger: "Risk Challenger", manager: "Trade Manager", reviewer: "Reviewer", news: "News Scout" };
const hold = (a?: number | null, b?: number | null) => {
  if (!a) return "—";
  const h = ((b || Date.now()) - a) / 3.6e6;
  return h < 1 ? `${Math.round(h * 60)}m` : h < 48 ? `${h.toFixed(1)}h` : `${(h / 24).toFixed(1)}d`;
};

export default function Trades({ arg, go }: { arg: string | null; go: (p: string, a?: string) => void }) {
  const [tab, setTab] = useState<"trades" | "setups">(arg === "setups" ? "setups" : "trades");
  const { data: trades } = usePoll<any[]>("/api/trades?limit=300", 30000);
  const { data: setups } = usePoll<any[]>(tab === "setups" ? "/api/setups?limit=150" : null, 30000);
  const [acct, setAcct] = useState("all");
  const [coin, setCoin] = useState("all");
  const [res, setRes] = useState<"all" | "win" | "loss" | "open">("all");
  const sel = arg && arg !== "setups" ? arg : null;

  const coins = useMemo(() => Array.from(new Set((trades || []).map((t) => t.coin))).sort(), [trades]);
  const list = (trades || []).filter((t) => (acct === "all" || t.account === acct) && (coin === "all" || t.coin === coin) &&
    (res === "all" || (res === "open" ? t.status !== "closed" : res === "win" ? (t.pnl ?? 0) > 0 && t.status === "closed" : (t.pnl ?? 0) <= 0 && t.status === "closed")));
  const closed = list.filter((t) => t.status === "closed");
  const net = closed.reduce((a, t) => a + (t.pnl || 0), 0);
  const wins = closed.filter((t) => t.pnl > 0).length;
  const rs = closed.filter((t) => t.r != null);
  const id = sel || (tab === "trades" && list[0] ? String(list[0].id) : null);

  return (
    <div className="tradespage">
      <Card className="tl-card" bodyClass="" title={undefined}>
        <Tabs value={tab} onChange={(v) => setTab(v)} tabs={[
          { v: "trades", l: "Trades", n: trades?.length, icon: "trades" },
          { v: "setups", l: "All setups", icon: "target" },
        ]} />
        {tab === "trades" ? <>
          <div className="filters">
            <Seg value={acct} onChange={setAcct} label="Account" options={[{ v: "all", l: "All" }, ...Object.entries(ACC).map(([k, [l, c]]) => ({ v: k, l: <><i className="adot" style={{ background: c }} />{l}</> }))]} />
            <div className="frow">
              <select className="sel3" value={coin} onChange={(e) => setCoin(e.target.value)} aria-label="Coin">
                <option value="all">All coins</option>{coins.map((c) => <option key={c}>{c}</option>)}</select>
              <Seg value={res} onChange={setRes} label="Result" options={[{ v: "all", l: "All" }, { v: "win", l: "Wins" }, { v: "loss", l: "Losses" }, { v: "open", l: "Open" }]} />
            </div>
            <div className="sumline">
              <span><b className="num">{closed.length}</b> closed</span>
              <span>win rate <b className="num">{closed.length ? Math.round(100 * wins / closed.length) + "%" : "—"}</b></span>
              <span>avg <b className={`num ${tone(rs.length ? rs.reduce((a, t) => a + t.r, 0) / rs.length : null)}`}>{rs.length ? fmt.r(rs.reduce((a, t) => a + t.r, 0) / rs.length) : "—"}</b></span>
              <span>net <b className={`num ${tone(net)}`}>{fmt.sUsd(net)}</b></span>
            </div>
          </div>
          {!trades ? <div className="body"><Rows n={8} h={34} /></div> : !list.length ? <div className="body">{trades.length ? <Empty icon="trades" title="No trades match">Change the filters.</Empty>
            : <Empty icon="trades" title="No trades yet">The first paper trade appears here as soon as a setup gets through.</Empty>}</div> : (
            <ul className="tlist">{list.map((t) => (
              <li key={t.id} className={String(t.id) === id ? "on" : ""} onClick={() => go("trades", String(t.id))}>
                <CoinIcon c={t.coin} size={24} />
                <div className="mid">
                  <div><b>{t.coin}</b> <Side s={t.side} /> <span className="tx2">{SETUP[t.setup] || t.setup}</span>{t.experimental && <Badge t="exp">EXPERIMENTAL</Badge>}</div>
                  <div className="tx3"><i className="adot" style={{ background: ACC[t.account]?.[1] }} /> {ACC[t.account]?.[0] || t.account} · {dayTime(t.opened)} · {t.status === "closed" ? (REASON[t.reason] || t.reason) : "open"} · {hold(t.opened, t.closed)}</div>
                </div>
                <div className="rt">
                  <b className={`num ${tone(t.pnl)}`}>{t.status === "closed" ? fmt.sUsd(t.pnl) : "open"}</b>
                  <span className={`num ${tone(t.r)}`}>{t.r != null ? fmt.r(t.r) : ""}</span>
                </div>
              </li>))}</ul>)}
        </> : <SetupList setups={setups} go={go} />}
      </Card>
      {tab === "trades" ? (id ? <Story key={id} id={id} /> : <Card><Empty icon="trades" title="No trades yet">Every paper trade from every account appears here, with its full story.</Empty></Card>)
        : <Card title="What happens to a setup" icon="info"><div className="tx2" style={{ lineHeight: 1.6 }}>
          The scanner flags a setup every time its rules fire. Each account then decides on its own: the rules account takes every setup that passes the
          risk limits; the AI accounts first ask the Chart Analyst and the Risk Challenger. A ✕ shows the stage that stopped it. Range (AI) is experimental and
          only trades range bounces. Click a setup that was ordered to open its trade.</div></Card>}
    </div>
  );
}

function SetupList({ setups, go }: { setups: any[] | null; go: (p: string, a?: string) => void }) {
  if (!setups) return <div className="body"><Rows n={8} h={34} /></div>;
  if (!setups.length) return <div className="body"><Empty icon="target" title="No setups yet">The scanner checks every 15 minutes.</Empty></div>;
  return (
    <ul className="tlist">{setups.map((r, i) => {
      const ss = stages(r);
      const end = PIPE.filter((p) => ss[p]).slice(-1)[0];
      const tid = Object.values(r.accounts).map((a: any) => a.trade_id).find(Boolean);
      return (
        <li key={i} onClick={() => tid && go("trades", String(tid))} className={tid ? "" : "noclick"}>
          <CoinIcon c={r.coin} size={24} />
          <div className="mid">
            <div><b>{r.coin}</b> {r.direction && <Side s={r.direction} />} <span className="tx2">{SETUP[r.setup] || r.setup}</span></div>
            <div className="tx3">{dayTime(r.ts)} · {(ss[end]?.note || "").slice(0, 90)}</div>
            <div className="accs">{Object.entries(r.accounts).map(([a, v]: any) => (
              <Badge key={a} t={(OUT[v.outcome] || ["", ""])[1]}><i className="adot" style={{ background: ACC[a]?.[1] }} />{ACC[a]?.[0] || a}: {(OUT[v.outcome] || [v.outcome])[0]}</Badge>))}</div>
          </div>
          <div className="rt"><span className={`gbadge static ${ss[end]?.st}`}>{ss[end]?.st === "pass" ? "✓" : ss[end]?.st === "skip" ? "–" : "✕"}</span></div>
        </li>
      );
    })}</ul>
  );
}

function Story({ id }: { id: string }) {
  const [d, setD] = useState<any>(null);
  const [candles, setCandles] = useState<number[][]>([]);
  const [err, setErr] = useState(false);
  useEffect(() => {
    api(`/api/trade/${id}`).then(async (t: any) => {
      setD(t);
      const c = await api<any>(`/api/candles?coin=${t.coin}&tf=15m&since=${t.window[0]}&until=${t.window[1]}`).catch(() => ({ candles: [] }));
      setCandles(c.candles || []);
    }).catch(() => setErr(true));
  }, [id]);

  const t = d?.trade;
  const { markers, lines } = useMemo(() => {
    const m: Marker[] = [], l: PLine[] = [];
    if (!t) return { markers: m, lines: l };
    const long = t.side === "long", bar = (ms: number) => Math.floor(ms / 1000 / 900) * 900;
    m.push({ time: bar(t.opened_ts), position: long ? "belowBar" : "aboveBar", color: long ? "#22c38e" : "#f2545b", shape: long ? "arrowUp" : "arrowDown", text: "entry" });
    if (t.closed_ts) m.push({ time: bar(t.closed_ts), position: long ? "aboveBar" : "belowBar", color: t.net_pnl >= 0 ? "#22c38e" : "#f2545b", shape: "circle", text: `exit ${fmt.sUsd(t.net_pnl)}` });
    for (const c of d.calls || []) if (c.agent !== "news") m.push({ time: bar(c.ts), position: "aboveBar", color: "#e3a948", shape: "square", text: AGENT[c.agent]?.split(" ")[1] || c.agent });
    l.push({ price: t.entry, color: "#9aa4b2", title: "entry" }, { price: t.stop, color: "#f2545b", title: "stop", style: "dashed" });
    if (d.tp1) l.push({ price: d.tp1, color: "#22c38e", title: "half off", style: "dashed" });
    if (t.target) l.push({ price: t.target, color: "#22c38e", title: "target", style: "dotted" });
    if (t.exit_price) l.push({ price: t.exit_price, color: t.net_pnl >= 0 ? "#22c38e" : "#f2545b", title: "exit", style: "dotted" });
    return { markers: m.sort((a, b) => a.time - b.time), lines: l };
  }, [d]);

  if (err) return <Card><Empty icon="alert" title="Couldn't load this trade" /></Card>;
  if (!d) return <Card><Rows n={10} h={26} /></Card>;
  const b = d.brief || {};
  const s = d.setup || {};
  const sr = b.support_resistance;
  const steps: { icon: any; who: string; ts?: number; tone?: string; body: React.ReactNode }[] = [];
  steps.push({ icon: "target", who: "Scanner flagged the setup", ts: s.ts || t.opened_ts, body: <>{(s.reasons || []).join(" · ") || SETUP[t.playbook]}</> });
  if (d.brief) steps.push({ icon: "layers", who: "Market brief", ts: s.ts, body: (
    <div className="kv3">
      <span>Session</span><b>{b.session || "—"}</b>
      <span>Volatility</span><b>{b.volatility?.label || "—"}</b>
      <span>Trend 15m / 1h / 4h</span><b>{["15m", "1h", "4h"].map((k) => b.structure?.[k]?.trend || "—").join(" / ")}</b>
      {b.positioning?.funding_hl_8h != null && <><span><Gl k="funding">Funding (8h)</Gl></span><b className="num">{(b.positioning.funding_hl_8h * 100).toFixed(4)}%</b></>}
      {sr?.support?.[0] && <><span><Gl k="support">Nearest support</Gl></span><b className="num">{fmt.px(sr.support[0].price)} <span className="tx3">({sr.support[0].strength}/3)</span></b></>}
      {sr?.resistance?.[0] && <><span><Gl k="resistance">Nearest resistance</Gl></span><b className="num">{fmt.px(sr.resistance[0].price)} <span className="tx3">({sr.resistance[0].strength}/3)</span></b></>}
      {b.setup_record?.backtest_2020_2026 && <><span>Setup's backtest</span><b className="num">{b.setup_record.backtest_2020_2026.trades} trades · PF {b.setup_record.backtest_2020_2026.profit_factor}</b></>}
      {(b.news_24h || []).length > 0 && <><span>News</span><b>{b.news_24h.length} story(ies) in 24h</b></>}
    </div>) });
  for (const c of (d.calls || []).filter((c: any) => c.ts <= t.opened_ts + 30 * 60_000)) steps.push(aiStep(c));
  if (!(d.calls || []).length && t.account === "id_plain") steps.push({ icon: "shield", who: "No AI review", body: "The rules account takes every setup that passes the risk limits. That makes it the baseline the AI accounts are compared against." });
  steps.push({ icon: "shield", who: "Risk layer sized it", ts: t.opened_ts, tone: "pass", body: (
    <div className="kv3"><span>Size</span><b className="num">{t.qty} {d.coin} at {t.leverage}×</b>
      <span>Risk if stopped</span><b className="num">{fmt.usd(d.risk_usd)}</b>
      <span>Entry / stop</span><b className="num">{fmt.px(t.entry)} / {fmt.px(t.stop)}</b>
      {d.tp1 && <><span>Half off at</span><b className="num">{fmt.px(d.tp1)}</b></>}</div>) });
  steps.push({ icon: "zap", who: "Order filled", ts: t.opened_ts, body: <>Maker limit order filled at <b className="num">{fmt.px(t.entry)}</b>.</> });
  for (const c of (d.calls || []).filter((c: any) => c.ts > t.opened_ts + 30 * 60_000)) steps.push(aiStep(c));
  if (d.half_taken) steps.push({ icon: "check", who: "Half taken", tone: "pass", body: <>Half the position closed at the first target ({fmt.sUsd(d.partial_pnl)}); the stop moved to breakeven.</> });
  if (t.status === "closed") steps.push({ icon: "flag", who: REASON[t.exit_reason] || t.exit_reason || "Closed", ts: t.closed_ts, tone: t.net_pnl >= 0 ? "pass" : "block", body: (
    <>Closed at <b className="num">{fmt.px(t.exit_price)}</b> after {hold(t.opened_ts, t.closed_ts)}: <b className={`num ${tone(t.net_pnl)}`}>{fmt.sUsd(t.net_pnl)}</b> ({fmt.r(d.r)}), after {fmt.usd(d.fees)} fees and {fmt.sUsd(-(d.funding || 0))} funding.</>) });
  else steps.push({ icon: "clock", who: "Still open", body: <>Stop now {fmt.px(d.stop_now ?? t.stop)}. Open for {hold(t.opened_ts, null)}.</> });
  if (d.review) steps.push({ icon: "ai", who: "Reviewer", tone: "ai", body: <>{d.review.cause && <div>{d.review.cause}</div>}{d.review.lesson && <div className="tx2" style={{ marginTop: 4 }}>Lesson: {d.review.lesson}</div>}</> });

  return (
    <Card className="story" bodyClass="" title={<><CoinIcon c={d.coin} size={20} /> {d.coin} <Side s={t.side} /> {SETUP[t.playbook] || t.playbook}</>}
      right={<>{d.experimental && <Badge t="exp">EXPERIMENTAL</Badge>}<Badge><i className="adot" style={{ background: ACC[t.account]?.[1] }} />{ACC[t.account]?.[0] || t.account}</Badge>
        <span className={`num big ${tone(t.net_pnl)}`}>{t.status === "closed" ? fmt.sUsd(t.net_pnl) : "open"}</span></>}>
      <div className="story-stats">
        <div><span>Result</span><b className={`num ${tone(d.r)}`}>{fmt.r(d.r)}</b></div>
        <div><span>Opened</span><b>{dayTime(t.opened_ts)}</b></div>
        <div><span>Held</span><b className="num">{hold(t.opened_ts, t.closed_ts)}</b></div>
        <div><span>Leverage</span><b className="num">{t.leverage}×</b></div>
        <div><span>Fees + funding</span><b className="num">{fmt.usd((d.fees || 0) + (d.funding || 0))}</b></div>
        <div><span>Trade</span><b className="num">#{t.id}</b></div>
      </div>
      <div className="story-chart">{candles.length ? <Candles candles={candles} markers={markers} lines={lines} height={window.innerWidth < 700 ? 260 : 330} fitKey={id} /> : <div className="body"><Rows n={6} h={40} /></div>}</div>
      <ol className="steps">{steps.map((st, i) => (
        <li key={i} className={st.tone || ""}>
          <span className="dot"><Icon n={st.icon} /></span>
          <div><div className="sh"><b>{st.who}</b>{st.ts && <span className="tx3">{dayTime(st.ts)}</span>}</div><div className="sb">{st.body}</div></div>
        </li>))}</ol>
    </Card>
  );
}

function aiStep(c: any) {
  const bad = c.verdict === "veto" || c.verdict === "exit" || c.severity === "serious";
  return {
    icon: "ai", who: `${AGENT[c.agent] || c.agent}: ${c.verdict === "approve" ? (c.agent === "challenger" ? "no serious objection" : "approved") : c.verdict}`,
    ts: c.ts, tone: bad ? "block" : "ai",
    body: <>{c.text || "—"}{c.chart && <a href={`/charts/${encodeURIComponent(c.chart)}`} target="_blank" rel="noreferrer" className="chartlink"><Icon n="eye" />chart it saw</a>}</>,
  };
}
