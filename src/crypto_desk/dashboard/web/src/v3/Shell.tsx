// v3 app frame: left nav, top bar (coin picker with live price + 24h, account switcher, status, clock), phone tab bar.
import { useEffect, useRef, useState } from "react";
import { Badge, CoinIcon, fmt, Icon, Popover, time, Tip, tone, useClock } from "./ui";
import type { IconName } from "./icons";

export const NAV: { id: string; label: string; icon: IconName; key: string; title: string }[] = [
  { id: "terminal", label: "Terminal", icon: "terminal", key: "1", title: "Terminal" },
  { id: "desk", label: "Agents", icon: "desk", key: "2", title: "Agent Desk" },
  { id: "trades", label: "Trades", icon: "trades", key: "3", title: "Trades" },
  { id: "results", label: "Results", icon: "results", key: "4", title: "Results" },
  { id: "ai", label: "AI", icon: "ai", key: "5", title: "AI & news" },
  { id: "help", label: "Help", icon: "help", key: "6", title: "Help" },
];

export function Nav({ page, go }: { page: string; go: (p: string) => void }) {
  return (
    <nav className="nav" aria-label="Main">
      <div className="nav-logo" title="crypto-desk"><Icon n="logo" /></div>
      {NAV.map((n) => (
        <a key={n.id} href={`#${n.id}`} className={page === n.id ? "on" : ""} onClick={(e) => { e.preventDefault(); go(n.id); }} title={`${n.title} (${n.key})`}>
          <Icon n={n.icon} /><span>{n.label}</span>
        </a>
      ))}
      <div className="grow" />
      <span className="paper">PAPER</span>
    </nav>
  );
}

export function MobileTabs({ page, go }: { page: string; go: (p: string) => void }) {
  return (
    <nav className="mtabs" aria-label="Main">
      {NAV.map((n) => (
        <a key={n.id} href={`#${n.id}`} className={page === n.id ? "on" : ""} onClick={(e) => { e.preventDefault(); go(n.id); }}>
          <Icon n={n.icon} /><span>{n.label}</span>
        </a>
      ))}
    </nav>
  );
}

/** Live mid prices from Hyperliquid's public websocket (falls back to the server's last price). */
export function useMids(coins: string[], on = true) {
  const [mids, setMids] = useState<Record<string, number>>({});
  const [flash, setFlash] = useState<Record<string, string>>({});
  const prev = useRef<Record<string, number>>({});
  useEffect(() => {
    if (!on) { setMids({}); return; }
    let ws: WebSocket | null = null, closed = false, timer: any;
    const open = () => {
      try { ws = new WebSocket("wss://api.hyperliquid.xyz/ws"); } catch { return; }
      ws.onopen = () => ws?.send(JSON.stringify({ method: "subscribe", subscription: { type: "allMids" } }));
      ws.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.channel !== "allMids") return;
        const next: Record<string, number> = {}, d: Record<string, string> = {};
        for (const c of coins) {
          const v = parseFloat(m.data.mids[c]);
          if (isNaN(v)) continue;
          next[c] = v;
          if (prev.current[c] && v !== prev.current[c]) d[c] = v > prev.current[c] ? "flash-up" : "flash-dn";
        }
        prev.current = { ...prev.current, ...next };
        setMids((x) => ({ ...x, ...next }));
        if (Object.keys(d).length) setFlash(d);
      };
      ws.onclose = () => { if (!closed) timer = setTimeout(open, 5000); };
    };
    open();
    return () => { closed = true; clearTimeout(timer); ws?.close(); };
  }, [coins.join(), on]);
  return { mids, flash };
}

/** Live candle for the chart, straight from Hyperliquid's public websocket (as an exchange's own chart does):
 *  the forming candle ticks with every trade and new candles appear on their own. Reconnects by itself. */
export function useLiveCandle(coin: string, tf: string, on = true) {
  const [bar, setBar] = useState<number[] | null>(null);
  const [status, setStatus] = useState<"live" | "connecting" | "stale" | "off">(on ? "connecting" : "off");
  const last = useRef(0);
  useEffect(() => {
    setBar(null);
    if (!on) { setStatus("off"); return; }
    let ws: WebSocket | null = null, closed = false, timer: any, retry = 1000;
    const open = () => {
      setStatus("connecting");
      try { ws = new WebSocket("wss://api.hyperliquid.xyz/ws"); } catch { timer = setTimeout(open, retry); return; }
      ws.onopen = () => { retry = 1000; ws?.send(JSON.stringify({ method: "subscribe", subscription: { type: "candle", coin, interval: tf } })); };
      ws.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.channel !== "candle" || m.data?.s !== coin || m.data?.i !== tf) return;
        const d = m.data;
        last.current = Date.now();
        setStatus("live");
        setBar([d.t, +d.o, +d.h, +d.l, +d.c, +d.v]);
      };
      ws.onclose = () => { if (!closed) { setStatus("connecting"); timer = setTimeout(open, retry); retry = Math.min(retry * 2, 30000); } };
      ws.onerror = () => ws?.close();
    };
    open();
    const ping = setInterval(() => {   // keep the connection open; flag a silent feed
      if (ws?.readyState === 1) ws.send(JSON.stringify({ method: "ping" }));
      if (last.current && Date.now() - last.current > 45000) setStatus("stale");
    }, 15000);
    return () => { closed = true; clearTimeout(timer); clearInterval(ping); ws?.close(); };
  }, [coin, tf, on]);
  return { bar, status };
}

export const ACCT_VIEW: { id: string; label: string; sub: string }[] = [
  { id: "all", label: "All accounts", sub: "Every intraday paper account" },
  { id: "id_plain", label: "Rules only", sub: "Control group: setups traded as-is" },
  { id: "id_ai", label: "With AI", sub: "Same setups, AI chart analyst reviews each" },
  { id: "id_aggr", label: "AI · 3% risk", sub: "Same AI calls, 3× the risk" },
  { id: "id_range", label: "Range (AI)", sub: "Experimental, kept apart from the comparison" },
];

export function TopBar({ coins, coin, setCoin, markets, ov, acct, setAcct, mids, flash, onSearch }: {
  coins: string[]; coin: string; setCoin: (c: string) => void; markets: any; ov: any; acct: string; setAcct: (a: string) => void;
  mids: Record<string, number>; flash: Record<string, string>; onSearch: () => void;
}) {
  const now = useClock();
  const [pick, setPick] = useState(false), [aOpen, setAOpen] = useState(false);
  const pickRef = useRef<HTMLDivElement>(null), aRef = useRef<HTMLButtonElement>(null);
  const m = markets?.[coin] || {};
  const last = mids[coin] ?? m.last;
  const ch = m.change_24h_pct;
  const pos = m.positioning || {};
  const hb = ov?.heartbeat || [];
  const late = hb.some((j: any) => j.status === "late"), down = hb.length && hb.every((j: any) => j.status === "idle");
  const intr = hb.find((j: any) => j.job === "intraday");
  const st = !hb.length ? "" : down ? "down" : late ? "late" : "ok";
  const ai = ov?.ai;
  const av = ACCT_VIEW.find((a) => a.id === acct) || ACCT_VIEW[0];
  const accounts = ov?.accounts || [];
  const eqOf = (id: string) => (id === "all" ? accounts.filter((a: any) => a.group === "intraday").reduce((s: number, a: any) => s + a.equity, 0) : accounts.find((a: any) => a.id === id)?.equity);
  const pnlOf = (id: string) => (id === "all" ? accounts.filter((a: any) => a.group === "intraday").reduce((s: number, a: any) => s + a.today, 0) : accounts.find((a: any) => a.id === id)?.today);

  return (
    <header className="top3">
      <div ref={pickRef} className={`coinpick ${pick ? "open" : ""}`} onClick={() => setPick((x) => !x)} role="button" aria-haspopup="listbox" aria-expanded={pick}>
        <CoinIcon c={coin} />
        <div style={{ display: "flex", flexDirection: "column", lineHeight: 1.15 }}>
          <span><span className="sym">{coin}</span><span className="pair">-USDC perp</span></span>
          <span className="hide-d" style={{ display: "none" }} />
        </div>
        <span key={last} className={`last num ${flash[coin] || ""}`}>{fmt.px(last)}</span>
        <span className={`num ${tone(ch)}`} style={{ fontSize: 12.5 }}>{fmt.pct(ch)}</span>
        <Icon n="chev" className="chev" />
      </div>
      <Popover open={pick} onClose={() => setPick(false)} anchor={pickRef} width={360}>
        <div className="hdr"><span /><span>Market</span><span style={{ textAlign: "right" }}>Price</span><span style={{ textAlign: "right", width: 64 }}>24h</span></div>
        {coins.map((c) => {
          const mm = markets?.[c] || {};
          return (
            <div key={c} className={`row ${c === coin ? "on" : ""}`} onClick={() => { setCoin(c); setPick(false); }} role="option" aria-selected={c === coin}>
              <CoinIcon c={c} size={22} />
              <span><b>{c}</b><span className="tx3" style={{ fontSize: 11 }}> -USDC</span></span>
              <span className={`num ${flash[c] || ""}`} key={mids[c]}>{fmt.px(mids[c] ?? mm.last)}</span>
              <span className={`num ${tone(mm.change_24h_pct)}`} style={{ width: 64, textAlign: "right" }}>{fmt.pct(mm.change_24h_pct)}</span>
            </div>
          );
        })}
      </Popover>
      <div className="sep hide-m" />
      <div className="mstats hide-m">
        <div className="mstat"><small>24h high</small><b className="num">{fmt.px(m.high_24h)}</b></div>
        <div className="mstat"><small>24h low</small><b className="num">{fmt.px(m.low_24h)}</b></div>
        <div className="mstat"><small><Tip title="Funding (8h equivalent)" body="What longs pay shorts on Hyperliquid, scaled to 8 hours. Positive = longs pay; very high = crowded longs."><span className="gl">Funding</span></Tip></small>
          <b className={`num ${tone(pos.funding_hl_8h)}`}>{pos.funding_hl_8h == null ? "—" : fmt.pct(pos.funding_hl_8h * 100, 4)}</b></div>
        <div className="mstat"><small>Open interest 24h</small><b className="num">{fmt.pct(pos.oi_change_24h_pct, 1)}</b></div>
        <div className="mstat"><small>Volatility</small><b>{m.volatility?.label ?? "—"}</b></div>
      </div>
      <div className="grow" />
      <button ref={aRef} className="btn hide-m" onClick={() => setAOpen((x) => !x)} aria-haspopup="listbox">
        <Icon n="wallet" />{av.label}
        <span className="num" style={{ color: "var(--tx)" }}>{fmt.usd(eqOf(acct), 0)}</span>
        <Icon n="chev" />
      </button>
      <Popover open={aOpen} onClose={() => setAOpen(false)} anchor={aRef} align="right" width={330}>
        {ACCT_VIEW.map((a) => (
          <div key={a.id} className={`row ${a.id === acct ? "on" : ""}`} style={{ gridTemplateColumns: "1fr auto" }} onClick={() => { setAcct(a.id); setAOpen(false); }}>
            <span><b>{a.label}</b>{a.id === "id_range" && <> <Badge t="brand">EXPERIMENTAL</Badge></>}<br /><span className="tx3" style={{ fontSize: 11.5 }}>{a.sub}</span></span>
            <span style={{ textAlign: "right" }}><span className="num">{fmt.usd(eqOf(a.id), 0)}</span><br />
              <span className={`num ${tone(pnlOf(a.id))}`} style={{ fontSize: 11.5 }}>{fmt.sUsd(pnlOf(a.id))} today</span></span>
          </div>
        ))}
      </Popover>
      {ai && (
        <Tip title="AI spend this month" body={`$${ai.spent?.toFixed(2)} of the $${ai.cap} monthly hard cap. The AI stops (and the rules carry on) if it is reached.`}>
          <span className="stat-pill hide-m"><Icon n="ai" width={13} height={13} style={{ color: "var(--ai)" }} /><span className="num">${ai.spent?.toFixed(2)}</span>
            <span className="meter3"><i style={{ width: `${Math.min(100, (ai.spent / (ai.cap || 1)) * 100)}%` }} /></span></span>
        </Tip>
      )}
      <Tip title="Bot status" body={st === "ok" ? `Running on the server. The intraday desk checks every 15 minutes; last run ${time(intr?.last)}.` : st === "late" ? "A scheduled job is late. Check the server." : "Waiting for the first status update."}>
        <span className="stat-pill"><span className={`dot3 ${st}`} /><span className="hide-m">{st === "ok" ? "Live" : st === "late" ? "Late" : st === "down" ? "Stopped" : "…"}</span>
          <span className="num tx3 hide-m">{time(intr?.last)}</span></span>
      </Tip>
      {ov?.demo && <Badge t="ai">DEMO<span className="hide-sm"> DATA</span></Badge>}
      <button className="btn ghost icon hide-m" onClick={onSearch} title="Search (⌘K)"><Icon n="search" /></button>
      <span className="num tx2 hide-m" style={{ fontSize: 12.5 }} title="London time">{time(now, { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</span>
    </header>
  );
}
