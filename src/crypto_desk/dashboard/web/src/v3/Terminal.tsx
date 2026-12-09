// v3 Terminal: chart with toolbar and overlays, "what's happening now" rail, and a dock of positions / orders /
// trades / close calls / agent log. Everything a trader needs on one screen.
import { useMemo, useState } from "react";
import { Candles, Marker, PLine } from "../components/charts";
import { api, usePoll } from "../lib/api";
import { useLiveCandle } from "./Shell";
import { Badge, Card, CoinIcon, dayTime, Empty, fmt, Gl, Icon, Rows, Seg, Sev, Side, Skel, Tabs, time, Tip, tone } from "./ui";

const TFS = [{ v: "15m", l: "15m" }, { v: "1h", l: "1h" }, { v: "4h", l: "4h" }, { v: "1d", l: "1D" }] as const;
type TF = (typeof TFS)[number]["v"];
const ACC_COLOR: Record<string, string> = { id_plain: "#8a96a8", id_ai: "#e3a948", id_aggr: "#d0709a", id_range: "#4f8cff" };
const ACC_SHORT: Record<string, string> = { id_plain: "Rules", id_ai: "AI", id_aggr: "AI 3%", id_range: "Range" };
const SETUP: Record<string, string> = { id_flush: "Liquidation flush", id_donchian4h: "4h breakout", id_range: "Range bounce", id_failed_break: "Failed breakout" };
const inAcct = (acct: string, a: string) => acct === "all" || acct === a;

export default function Terminal({ coin, setCoin, ov, acct, mids, go }: {
  coin: string; setCoin: (c: string) => void; ov: any; acct: string; mids: Record<string, number>; go: (p: string, a?: string) => void;
}) {
  const [tf, setTf] = useState<TF>("15m");
  const [show, setShow] = useState({ levels: true, range: true, trades: true, orders: true, triggers: true });
  const { data: ch, error } = usePoll<any>(`/api/chart?coin=${coin}&tf=${tf}`, 30000);
  const { bar: live, status: liveStatus } = useLiveCandle(coin, tf, !!ov && !ov.demo);   // demo data stays demo
  const { data: now } = usePoll<any>("/api/now", 30000);
  const rad = now?.radar?.find((r: any) => r.coin === coin);
  const lv = rad?.levels;

  const lines = useMemo<PLine[]>(() => {
    const out: PLine[] = [];
    if (show.levels && lv) {
      for (const s of lv.support.slice(0, 3)) out.push({ price: s.price, color: s.strength >= 3 ? "rgba(34,195,142,.75)" : "rgba(34,195,142,.4)", title: `S${s.strength >= 3 ? " ●●●" : s.strength === 2 ? " ●●" : " ●"}`, style: "dotted" });
      for (const r of lv.resistance.slice(0, 3)) out.push({ price: r.price, color: r.strength >= 3 ? "rgba(242,84,91,.75)" : "rgba(242,84,91,.4)", title: `R${r.strength >= 3 ? " ●●●" : r.strength === 2 ? " ●●" : " ●"}`, style: "dotted" });
    }
    if (show.triggers && rad?.breakout) {
      out.push({ price: rad.breakout.long_above, color: "rgba(169,179,193,.5)", title: "4h breakout ↑", style: "dashed" });
      out.push({ price: rad.breakout.short_below, color: "rgba(169,179,193,.5)", title: "4h breakout ↓", style: "dashed" });
    }
    for (const l of ch?.lines || []) {
      if (!inAcct(acct, l.account)) continue;
      if (l.kind === "order" && !show.orders) continue;
      if (l.kind !== "order" && !show.trades) continue;
      const c = l.kind === "stop" ? "#f2545b" : l.kind === "target" ? "#22c38e" : ACC_COLOR[l.account] || "#a9b3c1";
      out.push({ price: l.price, color: c, title: `${ACC_SHORT[l.account] || l.account} ${l.kind}`, style: l.kind === "entry" ? "solid" : "dashed" });
    }
    return out;
  }, [lv, rad, ch, show, acct]);

  const bands = useMemo(() => (show.range && lv?.range ? [{ top: lv.range.top, bottom: lv.range.bottom, valid: lv.range.valid }] : []), [lv, show.range]);
  const markers = useMemo<Marker[]>(() => !show.trades ? [] : (ch?.markers || []).filter((m: any) => inAcct(acct, m.account) && m.ts).map((m: any) => ({
    time: Math.floor(m.ts / 1000), position: (m.side === "long") === (m.kind === "entry") ? "belowBar" : "aboveBar",
    color: m.kind === "entry" ? ACC_COLOR[m.account] || "#a9b3c1" : (m.pnl ?? 0) >= 0 ? "#22c38e" : "#f2545b",
    shape: m.kind === "entry" ? (m.side === "long" ? "arrowUp" : "arrowDown") : "circle",
    text: m.kind === "entry" ? ACC_SHORT[m.account] : fmt.sUsd(m.pnl, 0),
  })), [ch, show.trades, acct]);

  const tog = (k: keyof typeof show, label: string, icon: any, tip: string) => (
    <Tip body={tip}><button className={`tog ${show[k] ? "on" : ""}`} onClick={() => setShow((s) => ({ ...s, [k]: !s[k] }))} aria-pressed={show[k]}><Icon n={icon} />{label}</button></Tip>
  );

  return (
    <div className="term">
      <div className="term-chart card3">
        <div className="tbar">
          <Seg value={tf} options={TFS.map((t) => ({ v: t.v, l: t.l }))} onChange={(v) => setTf(v)} label="Timeframe" />
          <span className="sep" />
          {tog("levels", "Levels", "layers", "Support (green) and resistance (red) found from swing points and busy volume zones. More dots = held more often.")}
          {tog("range", "Range", "range", "Shades the band price has been ranging in over the last day or two. Solid when it's a confirmed range (both edges tested twice).")}
          {tog("triggers", "Triggers", "target", "Where the 4h breakout setup would fire: a 4-hour close beyond these lines.")}
          {tog("trades", "Trades", "trades", "Entries, exits and open positions with their stop and target.")}
          {tog("orders", "Orders", "clock", "Resting limit orders waiting to fill.")}
          <span className="grow" />
          {error && <Badge t="dn" icon="alert">Chart data delayed</Badge>}
          {liveStatus !== "off" && <Tip body={liveStatus === "live" ? "Streaming every trade from Hyperliquid: the last candle moves as trades happen and new candles appear by themselves."
            : liveStatus === "stale" ? "No trades received for 45 seconds. Reconnecting automatically." : "Connecting to the live feed…"}>
            <span className={`livepill ${liveStatus}`}><i />{liveStatus === "live" ? "Live" : liveStatus === "stale" ? "Stale" : "Connecting"}</span></Tip>}
          <span className="tx3 hide-m" style={{ fontSize: 11.5 }}>Scroll left for older history</span>
        </div>
        <div className="chart-wrap">
          {!ch ? <div style={{ padding: 16 }}><Skel h={420} /></div> :
            <Candles candles={ch.candles} markers={markers} lines={lines} bands={bands} height="100%" fitKey={`${coin}:${tf}`} live={live}
              loadOlder={(before) => api<any>(`/api/history?coin=${coin}&tf=${tf}&before=${before}&limit=1000`)} />}
          {lv?.range && show.range && (
            <div className={`range-chip ${lv.range.valid ? "on" : ""}`}>
              <Icon n="range" width={13} height={13} />
              {lv.range.valid ? <>Ranging {fmt.px(lv.range.bottom)} – {fmt.px(lv.range.top)}</> :
                <Tip title="Not a confirmed range yet" body={<>Band of the last {lv.range.hours}h: {fmt.px(lv.range.bottom)} – {fmt.px(lv.range.top)}. {lv.range.why_not.join("; ")}.</>}>
                  <span>Band {fmt.px(lv.range.bottom)} – {fmt.px(lv.range.top)} · not a confirmed range</span></Tip>}
            </div>
          )}
        </div>
      </div>

      <aside className="term-rail">
        <NowCard now={now} />
        <RadarCard now={now} coin={coin} setCoin={setCoin} mids={mids} />
        <LevelsCard lv={lv} price={mids[coin] ?? rad?.price} coin={coin} />
        <NewsCard now={now} />
      </aside>

      <Dock ov={ov} acct={acct} now={now} go={go} setCoin={setCoin} mids={mids} />
    </div>
  );
}

function NowCard({ now }: { now: any }) {
  return (
    <Card title="What's happening now" icon="eye" sub={now ? `updated ${time(now.ts)}` : undefined}>
      {!now ? <Rows n={3} /> : (
        <p className="now-text">{now.summary.map((s: any, i: number) => <span key={i} className={s.tone ? `t-${s.tone}` : ""}>{s.t}</span>)}</p>
      )}
    </Card>
  );
}

function Closeness({ v, side }: { v?: number; side?: string | null }) {
  const p = Math.round((v ?? 0) * 100);
  return <span className="close-bar" title={`${p}% of the way to firing`}><i style={{ width: `${p}%`, background: side === "short" ? "var(--dn)" : side === "long" ? "var(--up)" : "var(--tx-4)" }} /></span>;
}

function RadarCard({ now, coin, setCoin, mids }: { now: any; coin: string; setCoin: (c: string) => void; mids: Record<string, number> }) {
  return (
    <Card title="Setup radar" icon="target" sub="how close each coin is to a trade" bodyClass="">
      {!now ? <div className="body"><Rows n={5} /></div> : (
        <table className="t3 radar">
          <thead><tr><th>Coin</th><th><Gl k="trend">Trend</Gl></th><th><Gl k="breakout">4h close</Gl></th><th className="r">Away</th></tr></thead>
          <tbody>
            {now.radar.map((r: any) => {
              const b = r.breakout || {};
              return (
                <tr key={r.coin} className={`click ${r.coin === coin ? "sel" : ""}`} onClick={() => setCoin(r.coin)}>
                  <td><span style={{ display: "inline-flex", gap: 7, alignItems: "center" }}><CoinIcon c={r.coin} size={18} /><b>{r.coin}</b></span></td>
                  <td>{r.trend === 1 ? <Tip body={`${r.trend_why}: only longs allowed.`}><Badge t="up">▲ Up</Badge></Tip> : r.trend === -1 ? <Tip body={`${r.trend_why}: only shorts allowed.`}><Badge t="dn">▼ Down</Badge></Tip> : <Tip body={`${r.trend_why || "Trend filters disagree"}: no trades either way.`}><Badge>Mixed</Badge></Tip>}</td>
                  <td>{b.side ? <span className="num tx2">{b.side === "long" ? ">" : "<"} {fmt.px(b.level)}</span> : <span className="tx3">—</span>}</td>
                  <td className="r">{b.side ? <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }}><Closeness v={b.closeness} side={b.side} /><span className="num">{fmt.n(Math.abs(b.dist_pct), 1)}%</span></span> : null}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Card>
  );
}

function LevelsCard({ lv, price, coin }: { lv: any; price?: number; coin: string }) {
  const dots = (s: number) => <span className="dots">{[1, 2, 3].map((i) => <i key={i} className={i <= s ? "on" : ""} />)}</span>;
  const row = (x: any, kind: "res" | "sup") => (
    <div className={`lv ${kind}`} key={kind + x.price}>
      <span className="num">{fmt.px(x.price)}</span>
      {dots(x.strength)}
      <span className="tx3">{x.touches ? `${x.touches} turns` : ""}{x.volume_node ? (x.touches ? " · " : "") + "busy zone" : ""}</span>
      <span className={`num ${kind === "res" ? "dn" : "up"}`}>{price ? fmt.pct((x.price / price - 1) * 100, 2) : ""}</span>
    </div>
  );
  return (
    <Card title={<>{coin} <Gl k="support">support</Gl> & <Gl k="resistance">resistance</Gl></>} icon="layers">
      {!lv ? <Rows n={6} h={14} /> : (
        <div className="lvs">
          {[...lv.resistance].slice(0, 3).reverse().map((x: any) => row(x, "res"))}
          <div className="lv now"><span className="num">{fmt.px(price)}</span><span className="tx3">price now</span></div>
          {lv.support.slice(0, 3).map((x: any) => row(x, "sup"))}
          <p className="explain" style={{ margin: "10px 0 0" }}>Found by code from 1h/4h turning points and the last week's busiest prices. The AI sees the same list.
            {lv.range && !lv.range.valid && <> No confirmed range right now ({lv.range.why_not[0]}).</>}</p>
        </div>
      )}
    </Card>
  );
}

function NewsCard({ now }: { now: any }) {
  const items = (now?.news?.items || []).slice(0, 6);
  const active = now?.news?.active || [];
  return (
    <Card title="News" icon="news" sub={<Gl k="severity">scored 0–10</Gl>} bodyClass="">
      {!now ? <div className="body"><Rows n={4} /></div> : (
        <>
          {active.length > 0 && <div className="news-alert"><Icon n="alert" width={14} height={14} />{active.length} story{active.length > 1 ? "ies" : ""} blocking trades right now</div>}
          {items.length === 0 ? <div className="body"><Empty icon="news" title="Quiet news flow">The scout reads crypto and macro headlines every 15 minutes and scores anything that could move these coins.</Empty></div> :
            <ul className="news3">{items.map((n: any, i: number) => (
              <li key={i}>
                <Sev v={n.severity ?? 0} />
                <div>
                  <a href={n.url || undefined} target="_blank" rel="noreferrer">{n.title}</a>
                  <span className="tx3">{n.source} · {time(n.ts || n.scored_ts)}{n.coins?.length ? ` · ${n.coins.join(", ")}` : ""}{!n.confirmed && n.severity >= 4 ? " · unconfirmed" : ""}</span>
                </div>
              </li>
            ))}</ul>}
        </>
      )}
    </Card>
  );
}

type DockTab = "positions" | "orders" | "trades" | "close" | "log";
function Dock({ ov, acct, now, go, setCoin, mids }: { ov: any; acct: string; now: any; go: (p: string, a?: string) => void; setCoin: (c: string) => void; mids: Record<string, number> }) {
  const [tab, setTab] = useState<DockTab>("positions");
  const { data: trades } = usePoll<any[]>("/api/trades", 60000);
  const { data: agents } = usePoll<any>("/api/agents", 30000);
  const accts = (ov?.accounts || []).filter((a: any) => a.group === "intraday" && inAcct(acct, a.id));
  const pos = accts.flatMap((a: any) => a.positions.map((p: any) => ({ ...p, account: a.id })));
  const ords = accts.flatMap((a: any) => (a.order_list || []).map((o: any) => ({ ...o, account: a.id })));
  const tr = (trades || []).filter((t: any) => inAcct(acct, t.account) && t.status === "closed").slice(0, 40);
  const cc = now?.close_calls || [];
  const log = (agents?.recent || []).filter((r: any) => inAcct(acct, r.account)).slice(0, 40);
  const acc = (a: string) => <span className="acc-tag" style={{ color: ACC_COLOR[a] }}><i style={{ background: ACC_COLOR[a] }} />{ACC_SHORT[a] || a}</span>;
  const OUT: Record<string, [string, string]> = {
    ordered: ["Order placed", "up"], rejected_ai: ["AI vetoed", "ai"], rejected_risk: ["Risk said no", ""], filtered: ["Filtered", ""],
    rejected_news: ["News block", "dn"], throttled: ["Logged (AI cap)", ""], order_failed: ["Order failed", "dn"],
  };
  return (
    <div className="term-dock card3">
      <Tabs value={tab} onChange={setTab} tabs={[
        { v: "positions", l: "Positions", n: pos.length }, { v: "orders", l: "Open orders", n: ords.length },
        { v: "trades", l: "Trade history" }, { v: "close", l: <Gl k="close">Close calls</Gl>, n: cc.length }, { v: "log", l: "Agent log" },
      ]} right={<span className="tx3 hide-m" style={{ fontSize: 11.5 }}>{acct === "all" ? "All intraday accounts" : ACC_SHORT[acct]}</span>} />
      <div className="dock-body">
        {tab === "positions" && (pos.length === 0 ? <Empty icon="shield" title="No open positions">The desk is flat. It enters only when a setup fires and passes the trend, news and risk checks{acct === "id_ai" || acct === "all" ? ", plus the AI review on AI accounts" : ""}.</Empty> :
          <table className="t3"><thead><tr><th>Account</th><th>Market</th><th>Side</th><th className="r">Size</th><th className="r">Entry</th><th className="r">Mark</th><th className="r">Stop</th><th className="r">Target</th><th className="r">P&L</th><th>Setup</th><th>Opened</th></tr></thead>
            <tbody>{pos.map((p: any, i: number) => {
              const mk = mids[p.coin] ?? now?.radar?.find((r: any) => r.coin === p.coin)?.price;   // live mid when streaming
              const pnl = mk ? (mk - p.entry) * p.qty * (p.side === "long" ? 1 : -1) : null;
              return <tr key={i} className="click" onClick={() => setCoin(p.coin)}><td>{acc(p.account)}</td><td><b>{p.coin}</b></td><td><Side s={p.side} /></td><td className="r num">{fmt.n(p.qty, 4)}</td>
                <td className="r num">{fmt.px(p.entry)}</td><td className="r num">{fmt.px(mk)}</td><td className="r num dn">{fmt.px(p.stop)}</td><td className="r num up">{fmt.px(p.tp1 ?? p.target)}</td>
                <td className={`r num ${tone(pnl)}`}>{fmt.sUsd(pnl)}</td><td className="tx2">{SETUP[p.setup] || p.setup || "—"}</td><td className="tx3">{dayTime(p.opened)}</td></tr>;
            })}</tbody></table>)}
        {tab === "orders" && (ords.length === 0 ? <Empty icon="clock" title="No resting orders">Entries are maker limit orders placed just inside the signal price; they expire after an hour if price doesn't come back to them.</Empty> :
          <table className="t3"><thead><tr><th>Account</th><th>Market</th><th>Side</th><th className="r">Limit</th><th className="r">Stop</th><th className="r">First target</th><th>Setup</th><th>Expires</th></tr></thead>
            <tbody>{ords.map((o: any, i: number) => <tr key={i}><td>{acc(o.account)}</td><td><b>{o.coin}</b></td><td><Side s={o.side} /></td><td className="r num">{fmt.px(o.price)}</td>
              <td className="r num dn">{fmt.px(o.stop)}</td><td className="r num up">{fmt.px(o.tp1)}</td><td className="tx2">{SETUP[o.setup] || o.setup}</td><td className="tx3">{time(o.expires)}</td></tr>)}</tbody></table>)}
        {tab === "trades" && (tr.length === 0 ? <Empty icon="trades" title="No closed trades for this view yet">Each closed trade shows here with its result in dollars and in R. Click one to replay it on the chart.</Empty> :
          <table className="t3"><thead><tr><th>Closed</th><th>Account</th><th>Market</th><th>Side</th><th>Setup</th><th className="r">Entry</th><th className="r">Exit</th><th className="r">P&L</th><th className="r"><Gl k="R">R</Gl></th><th>Why it closed</th></tr></thead>
            <tbody>{tr.map((t: any) => <tr key={t.id} className="click" onClick={() => go("replay", String(t.id))}><td className="tx3">{dayTime(t.closed)}</td><td>{acc(t.account)}</td><td><b>{t.coin}</b></td><td><Side s={t.side} /></td>
              <td className="tx2">{SETUP[t.setup] || t.setup}</td><td className="r num">{fmt.px(t.entry)}</td><td className="r num">{fmt.px(t.exit)}</td><td className={`r num ${tone(t.pnl)}`}>{fmt.sUsd(t.pnl)}</td>
              <td className={`r num ${tone(t.r)}`}>{fmt.r(t.r)}</td><td className="tx2">{(t.reason || "").replace(/_/g, " ")}</td></tr>)}</tbody></table>)}
        {tab === "close" && (cc.length === 0 ? <Empty icon="eye" title="No near misses this week">When a setup almost fires (a violent candle that fails one test, or a 4h close just short of the trigger) it shows here with what price did next.</Empty> :
          <table className="t3"><thead><tr><th>When</th><th>Market</th><th>Setup</th><th>Side</th><th>What happened</th><th>Why no trade</th><th className="r">Next 4h best</th><th className="r">worst</th></tr></thead>
            <tbody>{cc.map((c: any, i: number) => <tr key={i} className="click" onClick={() => setCoin(c.coin)}><td className="tx3">{dayTime(c.ts)}</td><td><b>{c.coin}</b></td><td className="tx2">{SETUP[c.setup]}</td>
              <td>{c.side ? <Side s={c.side} /> : "—"}</td><td className="wrap tx2" style={{ maxWidth: 260 }}>{c.what}</td><td className="wrap" style={{ maxWidth: 300 }}>{c.missed_by.join("; ")}</td>
              <td className="r num up">{c.after ? fmt.pct(c.after.best_pct, 1) : "—"}</td><td className="r num dn">{c.after ? fmt.pct(c.after.worst_pct, 1) : "—"}</td></tr>)}</tbody></table>)}
        {tab === "log" && (log.length === 0 ? <Empty icon="desk" title="No decisions yet">Every setup the scanner flags is logged here with what each account did about it.</Empty> :
          <table className="t3"><thead><tr><th>When</th><th>Account</th><th>Market</th><th>Setup</th><th>Side</th><th>Outcome</th></tr></thead>
            <tbody>{log.map((r: any, i: number) => { const o = OUT[r.outcome] || [r.outcome, ""]; return <tr key={i}><td className="tx3">{dayTime(r.ts)}</td><td>{acc(r.account)}</td><td><b>{r.coin}</b></td>
              <td className="tx2">{SETUP[r.setup] || r.setup}</td><td>{r.direction ? <Side s={r.direction} /> : "—"}</td><td><Badge t={o[1]}>{o[0]}</Badge></td></tr>; })}</tbody></table>)}
      </div>
    </div>
  );
}
