import { acctName } from "../lib/format";
import { Command } from "cmdk";
import { AnimatePresence, motion } from "motion/react";
import { ReactNode, useEffect, useMemo, useRef, useState } from "react";
import { fundPct, n2, pct, px, SETUP, tLondon } from "../lib/format";
import { useClock } from "./ui";

export const PAGES: { id: string; title: string; key: string; icon: ReactNode }[] = [
  { id: "overview", title: "Control room", key: "1", icon: <svg viewBox="0 0 16 16"><rect x="2" y="2" width="5" height="5" /><rect x="9" y="2" width="5" height="5" /><rect x="2" y="9" width="5" height="5" /><rect x="9" y="9" width="5" height="5" /></svg> },
  { id: "desk", title: "Agent desk", key: "2", icon: <svg viewBox="0 0 16 16"><circle cx="3.5" cy="8" r="1.8" /><circle cx="12.5" cy="4" r="1.8" /><circle cx="12.5" cy="12" r="1.8" /><path d="M5.3 7.3 10.7 4.7M5.3 8.7l5.4 2.6" /></svg> },
  { id: "markets", title: "Markets", key: "3", icon: <svg viewBox="0 0 16 16"><path d="M4 3v10M4 5H2.5v5H4M10 2v12M10 4H8.5v6H10" /></svg> },
  { id: "decisions", title: "Decisions", key: "4", icon: <svg viewBox="0 0 16 16"><path d="M3 3h10M3 8h10M3 13h6" /></svg> },
  { id: "analytics", title: "Analytics", key: "5", icon: <svg viewBox="0 0 16 16"><path d="M2 13h12M4 11V8M7 11V5M10 11V7M13 11V3" /></svg> },
  { id: "learning", title: "AI & learning", key: "6", icon: <svg viewBox="0 0 16 16"><path d="M8 2v12M3 14h10M3.5 5h9M3.5 5 2 9h3zM12.5 5 11 9h3z" /></svg> },
  { id: "replay", title: "Trade replay", key: "7", icon: <svg viewBox="0 0 16 16"><path d="M5 3.5v9l7-4.5z" /></svg> },
];

export function Rail({ page, go }: { page: string; go: (p: string) => void }) {
  return (
    <aside className="rail">
      <div className="brand">
        <svg viewBox="0 0 20 20" fill="none"><rect x=".5" y=".5" width="19" height="19" rx="4" stroke="#262b33" /><path d="M4 13.5l4-4 3 3 5-6" stroke="#d9a44a" strokeWidth="1.7" strokeLinecap="round" strokeLinejoin="round" /></svg>
        crypto-desk <small>v2</small>
      </div>
      {PAGES.map((p) => (
        <a key={p.id} href={`#${p.id}`} className={`navi ${page === p.id ? "on" : ""}`} onClick={(e) => { e.preventDefault(); go(p.id); }}>
          {p.icon}{p.title}<kbd>{p.key}</kbd>
        </a>
      ))}
      <div className="rail-foot"><b>Paper trading only</b>No exchange keys, no real orders. Prices from Hyperliquid public data. Local and read-only.</div>
    </aside>
  );
}

export function Topbar({ title, ov, onPalette }: { title: string; ov: any; onPalette: () => void }) {
  const now = useClock();
  const hb = ov?.heartbeat || [];
  const st = hb.some((j: any) => j.status === "late") ? "late" : hb.length && hb.every((j: any) => j.status === "idle") ? "down" : hb.length ? "ok" : "";
  const intr = hb.find((j: any) => j.job === "intraday");
  const ai = ov?.ai;
  return (
    <div className="topbar">
      <h1>{title}</h1>
      <span className="badge paper">PAPER</span>
      {ov?.demo && <span className="badge demo"><span className="long">DEMO DATA · NOT REAL</span><span className="short">DEMO</span></span>}
      <div className="spacer" />
      <div className="status" title="Scheduled jobs">
        <span className={`dot ${st}`} />
        <span>{st === "ok" ? `Live · last run ${tLondon(intr?.last)}` : st === "late" ? "A job is late" : st === "down" ? "Not running" : "Connecting"}</span>
      </div>
      {ai && (
        <div className="pill" title="AI spend this month vs the hard cap">
          <span className="num">AI ${n2.format(ai.spent)} / ${ai.cap}</span>
          <span className="bar"><i style={{ width: `${Math.min(100, (ai.spent / (ai.cap || 1)) * 100)}%`, background: ai.spent >= ai.cap * 0.8 ? "var(--accent)" : undefined }} /></span>
        </div>
      )}
      <button className="kbtn" onClick={onPalette}>Search <kbd>⌘K</kbd></button>
      <div className="clock" title="London time">{tLondon(now, { hour: "2-digit", minute: "2-digit", second: "2-digit" })}</div>
    </div>
  );
}

/** Live mid prices over Hyperliquid's public websocket, plus 24h change / funding / OI from the market brief. */
export function Ticker({ coins, markets }: { coins: string[]; markets: any }) {
  const [mids, setMids] = useState<Record<string, number>>({});
  const prev = useRef<Record<string, number>>({});
  const [dir, setDir] = useState<Record<string, string>>({});
  useEffect(() => {
    let ws: WebSocket | null = null, closed = false, timer: any;
    const open = () => {
      ws = new WebSocket("wss://api.hyperliquid.xyz/ws");
      ws.onopen = () => ws?.send(JSON.stringify({ method: "subscribe", subscription: { type: "allMids" } }));
      ws.onmessage = (e) => {
        const m = JSON.parse(e.data);
        if (m.channel !== "allMids") return;
        const next: Record<string, number> = {};
        const d: Record<string, string> = {};
        for (const c of coins) {
          const v = parseFloat(m.data.mids[c]);
          if (!isNaN(v)) {
            next[c] = v;
            if (prev.current[c] && v !== prev.current[c]) d[c] = v > prev.current[c] ? "flash-up" : "flash-dn";
          }
        }
        prev.current = { ...prev.current, ...next };
        setMids((x) => ({ ...x, ...next }));
        if (Object.keys(d).length) setDir(d);
      };
      ws.onclose = () => { if (!closed) timer = setTimeout(open, 5000); };
    };
    open();
    return () => { closed = true; clearTimeout(timer); ws?.close(); };
  }, [coins.join()]);
  return (
    <div className="ticker">
      {coins.map((c) => {
        const m = markets?.[c] || {};
        const p = m.positioning || {};
        const last = mids[c] ?? m.last;
        return (
          <div className="tick-item" key={c}>
            <b>{c}</b>
            <span key={last} className={`px num ${dir[c] || ""}`}>{px(last)}</span>
            <span className={`num ${m.change_24h_pct >= 0 ? "pos" : "neg"}`}>{pct(m.change_24h_pct)}</span>
            <span className="k">funding</span><span className="num">{fundPct(p.funding_hl_8h)}</span>
            <span className="k">OI 24h</span><span className={`num ${(p.oi_change_24h_pct ?? 0) >= 0 ? "t2" : "t2"}`}>{pct(p.oi_change_24h_pct)}</span>
            <span className="k">regime</span><span className="t2">{m.volatility?.label ?? "—"}</span>
          </div>
        );
      })}
      <div className="tick-item"><span className="k">live mids · Hyperliquid websocket</span></div>
    </div>
  );
}

export function Palette({ open, onClose, go, trades, decisions }: { open: boolean; onClose: () => void; go: (p: string, arg?: string) => void; trades: any[]; decisions: any[] }) {
  useEffect(() => {
    const k = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [onClose]);
  if (!open) return null;
  return (
    <div className="cmdk-wrap" onClick={onClose}>
      <div onClick={(e) => e.stopPropagation()}>
        <Command label="Command palette" loop>
          <Command.Input autoFocus placeholder="Jump to a page, a trade or a decision…" />
          <Command.List>
            <Command.Empty>Nothing matches.</Command.Empty>
            <Command.Group heading="Pages">
              {PAGES.map((p) => <Command.Item key={p.id} value={`page ${p.title}`} onSelect={() => { go(p.id); onClose(); }}>{p.title}<kbd>{p.key}</kbd></Command.Item>)}
              {["BTC", "ETH", "SOL"].map((c) => <Command.Item key={c} value={`market ${c} chart`} onSelect={() => { go("markets", c); onClose(); }}>{c} market brief + chart</Command.Item>)}
            </Command.Group>
            {trades.length > 0 && (
              <Command.Group heading="Replay a trade">
                {trades.slice(0, 30).map((t) => (
                  <Command.Item key={t.id} value={`trade ${t.id} ${t.coin} ${t.side} ${t.account} ${SETUP[t.setup] || t.setup}`} onSelect={() => { go("replay", String(t.id)); onClose(); }}>
                    #{t.id} {t.coin} {t.side} · {SETUP[t.setup] || t.setup} · {acctName(t.account)}
                    <span className={`num ${t.pnl >= 0 ? "pos" : "neg"}`} style={{ marginLeft: "auto" }}>{t.pnl == null ? "open" : (t.pnl >= 0 ? "+" : "") + t.pnl.toFixed(2)}</span>
                  </Command.Item>
                ))}
              </Command.Group>
            )}
            {decisions.length > 0 && (
              <Command.Group heading="Recent decisions">
                {decisions.slice(0, 12).map((d, i) => (
                  <Command.Item key={i} value={`decision ${d.coin} ${d.setup} ${d.outcome} ${i}`} onSelect={() => { go("decisions"); onClose(); }}>
                    {d.coin} {SETUP[d.setup] || d.setup} {d.direction} · {acctName(d.account)}: {String(d.outcome).replace("_", " ")}
                  </Command.Item>
                ))}
              </Command.Group>
            )}
          </Command.List>
        </Command>
      </div>
    </div>
  );
}

export type Toast = { id: number; title: string; body: string; tone: "pos" | "neg" | "acc" | "" };
export function Toasts({ items, dismiss }: { items: Toast[]; dismiss: (id: number) => void }) {
  return (
    <div className="toasts">
      <AnimatePresence>
        {items.map((t) => (
          <motion.div key={t.id} className="toast" initial={{ opacity: 0, y: 12 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0, x: 30 }}
                      transition={{ duration: 0.25 }} onClick={() => dismiss(t.id)}>
            <div className="tt"><span className={`dot ${t.tone === "pos" ? "ok" : t.tone === "neg" ? "down" : "late"}`} style={{ animation: "none" }} />{t.title}</div>
            <div className="t2">{t.body}</div>
          </motion.div>
        ))}
      </AnimatePresence>
    </div>
  );
}

/** Watches the agent feed and raises a toast for every new decision. */
export function useDecisionToasts(recent: any[] | undefined, push: (t: Omit<Toast, "id">) => void) {
  const seen = useRef<Set<string> | null>(null);
  useMemo(() => {
    if (!recent) return;
    const keys = recent.map((r) => `${r.account}|${r.ts}|${r.outcome}`);
    if (seen.current === null) { seen.current = new Set(keys); return; }
    for (const r of recent) {
      const k = `${r.account}|${r.ts}|${r.outcome}`;
      if (seen.current.has(k)) continue;
      seen.current.add(k);
      const who = acctName(r.account) + " account";
      const tone = r.outcome === "ordered" ? "pos" : r.outcome === "rejected_ai" ? "acc" : "neg";
      push({ title: `${who}: ${String(r.outcome).replace("_", " ")}`, body: `${r.coin} ${SETUP[r.setup] || r.setup} ${r.direction}`, tone });
    }
  }, [recent]);
}
