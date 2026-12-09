// v3 component library: cards, badges, segmented controls, tabs, glossary tooltips, empty states, skeletons.
import { ReactNode, useEffect, useLayoutEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { I, IconName } from "./icons";

/* ------------------------------------------------------------------ formatting (one place for £/$, %, R) */
const nf = (d: number) => new Intl.NumberFormat("en-GB", { minimumFractionDigits: d, maximumFractionDigits: d });
const F = [nf(0), nf(1), nf(2), nf(3), nf(4), nf(5), nf(6)];
export const fmt = {
  /** price with sensible decimals for the coin's size */
  px: (x?: number | null) => (x == null || isNaN(x) ? "—" : x >= 1000 ? F[1].format(x) : x >= 10 ? F[2].format(x) : x >= 1 ? F[4].format(x) : F[5].format(x)),
  usd: (x?: number | null, d = 2) => (x == null ? "—" : (x < 0 ? "−$" : "$") + F[d].format(Math.abs(x))),
  sUsd: (x?: number | null, d = 2) => (x == null ? "—" : (x > 0 ? "+$" : x < 0 ? "−$" : "$") + F[d].format(Math.abs(x))),
  pct: (x?: number | null, d = 2) => (x == null ? "—" : (x > 0 ? "+" : x < 0 ? "−" : "") + F[d].format(Math.abs(x)) + "%"),
  r: (x?: number | null) => (x == null ? "—" : (x > 0 ? "+" : x < 0 ? "−" : "") + F[2].format(Math.abs(x)) + "R"),
  n: (x?: number | null, d = 0) => (x == null ? "—" : F[d].format(x)),
};
export const tone = (x?: number | null) => (x == null || x === 0 ? "" : x > 0 ? "up" : "dn");
export const TZ = "Europe/London";
export const time = (ms?: number | null, o: Intl.DateTimeFormatOptions = { hour: "2-digit", minute: "2-digit" }) =>
  ms ? new Intl.DateTimeFormat("en-GB", { timeZone: TZ, ...o }).format(new Date(ms)) : "—";
export const dayTime = (ms?: number | null) => time(ms, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
export const ago = (ms?: number | null) => {
  if (!ms) return "—";
  const s = Math.max(0, (Date.now() - ms) / 1000);
  return s < 60 ? "just now" : s < 3600 ? `${Math.round(s / 60)}m ago` : s < 172800 ? `${Math.round(s / 3600)}h ago` : `${Math.round(s / 86400)}d ago`;
};

/* ------------------------------------------------------------------ glossary (plain-English tooltips) */
export const GLOSSARY: Record<string, [string, string]> = {
  R: ["R (risk unit)", "Profit or loss measured in units of the risk taken. Risking $20 and making $30 is +1.5R."],
  support: ["Support", "A price where buyers have stepped in before: price turned up there several times. Stronger the more often it held."],
  resistance: ["Resistance", "A price where sellers have stepped in before: price turned down there several times."],
  range: ["Range", "Price going sideways between a floor (support) and a ceiling (resistance), touching both more than once."],
  trend: ["Trend filter", "Longs only when the 4-hour trend and the daily 200-day average both point up; shorts only when both point down."],
  breakout: ["4h breakout", "A 4-hour candle closes above the highest high (or below the lowest low) of the last 55 four-hour candles."],
  flush: ["Liquidation flush", "A sudden, very large 15-minute candle on heavy volume, often forced selling or buying. The bot fades it on BTC."],
  atr: ["ATR", "Average True Range: how far price normally moves in one candle. Used to size stops and measure distance."],
  severity: ["News severity", "0–10 score from the news scout. 4+ blocks trades against the news, 6+ also closes them and halves new size."],
  funding: ["Funding", "The fee longs pay shorts (or the reverse) every hour on perpetual futures. High funding means crowded longs."],
  paper: ["Paper trading", "Simulated trades with real prices, fees and funding. No real money is ever used."],
  experimental: ["Experimental account", "Kept apart from the main rules-vs-AI comparison. The mechanical version of this idea lost money in testing, so here the AI decides."],
  profit_factor: ["Profit factor", "Money won on winning trades divided by money lost on losing trades. Above 1 makes money; 1.3+ is solid after costs."],
  drawdown: ["Drawdown", "How far the account is below its previous high, in %. Shows the worst losing stretch you would have had to sit through."],
  win_rate: ["Win rate", "Share of closed trades that made money. A low win rate can still be profitable if winners are bigger than losers."],
  close: ["Close call", "A setup that almost triggered. Shown with what price did next, so you can see if the filter helped."],
};

export function Gl({ k, children }: { k: keyof typeof GLOSSARY | string; children?: ReactNode }) {
  const g = GLOSSARY[k];
  if (!g) return <>{children}</>;
  return <Tip title={g[0]} body={g[1]}><span className="gl">{children ?? g[0]}</span></Tip>;
}

export function Tip({ title, body, children }: { title?: string; body: ReactNode; children: ReactNode }) {
  const ref = useRef<HTMLSpanElement>(null);
  const [pos, setPos] = useState<{ x: number; y: number } | null>(null);
  const show = () => {
    const r = ref.current?.getBoundingClientRect();
    if (r) setPos({ x: Math.min(window.innerWidth - 316, Math.max(8, r.left)), y: r.bottom + 8 });
  };
  return (
    <span ref={ref} onMouseEnter={show} onMouseLeave={() => setPos(null)} onFocus={show} onBlur={() => setPos(null)} tabIndex={0} style={{ outline: "none" }}>
      {children}
      {pos && createPortal(<div className="tip3" style={{ left: pos.x, top: pos.y }}>{title && <b>{title}</b>}{body}</div>, document.body)}
    </span>
  );
}

/* ------------------------------------------------------------------ primitives */
export function Icon({ n, ...p }: { n: IconName } & React.SVGProps<SVGSVGElement>) {
  const C = I[n];
  return <C {...p} />;
}

export function Card({ title, sub, right, children, className = "", bodyClass = "body", icon }: {
  title?: ReactNode; sub?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; bodyClass?: string; icon?: IconName;
}) {
  return (
    <section className={`card3 ${className}`}>
      {(title || right) && (
        <header>
          {icon && <Icon n={icon} width={15} height={15} style={{ color: "var(--tx-3)" }} />}
          {title && <h3>{title}</h3>}
          {sub && <span className="sub">{sub}</span>}
          {right && <div className="r">{right}</div>}
        </header>
      )}
      <div className={bodyClass}>{children}</div>
    </section>
  );
}

export function Badge({ t = "", children, icon }: { t?: string; children: ReactNode; icon?: IconName }) {
  return <span className={`bdg ${t}`}>{icon && <Icon n={icon} />}{children}</span>;
}

export function Sev({ v }: { v: number }) {
  const c = v >= 8 ? "s4" : v >= 6 ? "s3" : v >= 4 ? "s2" : "s1";
  return <Tip title={`Severity ${v}/10`} body={GLOSSARY.severity[1]}><span className={`sev ${c}`}>{v}</span></Tip>;
}

export function Side({ s }: { s: string }) {
  return <span className={`side3 ${s}`}>{s === "long" ? "LONG" : "SHORT"}</span>;
}

export function Seg<T extends string>({ value, options, onChange, label }: {
  value: T; options: { v: T; l: ReactNode; title?: string }[]; onChange: (v: T) => void; label?: string;
}) {
  return (
    <div className="seg3" role="tablist" aria-label={label}>
      {options.map((o) => (
        <button key={o.v} className={o.v === value ? "on" : ""} onClick={() => onChange(o.v)} title={o.title} role="tab" aria-selected={o.v === value}>{o.l}</button>
      ))}
    </div>
  );
}

export function Tabs<T extends string>({ value, tabs, onChange, right }: {
  value: T; tabs: { v: T; l: ReactNode; n?: number | null; icon?: IconName }[]; onChange: (v: T) => void; right?: ReactNode;
}) {
  return (
    <div className="tabs3" role="tablist">
      {tabs.map((t) => (
        <button key={t.v} className={t.v === value ? "on" : ""} onClick={() => onChange(t.v)} role="tab" aria-selected={t.v === value}>
          {t.icon && <Icon n={t.icon} width={14} height={14} />}{t.l}{t.n != null && t.n > 0 && <span className="cnt">{t.n}</span>}
        </button>
      ))}
      {right && <div className="r">{right}</div>}
    </div>
  );
}

export function Empty({ icon = "info", title, children }: { icon?: IconName; title: string; children?: ReactNode }) {
  return <div className="empty3"><Icon n={icon} /><div><b>{title}</b>{children && <p>{children}</p>}</div></div>;
}

export function Skel({ h = 14, w = "100%", r }: { h?: number; w?: number | string; r?: number }) {
  return <div className="sk3" style={{ height: h, width: w, borderRadius: r }} />;
}

export function Rows({ n = 4, h = 18 }: { n?: number; h?: number }) {
  return <div style={{ display: "grid", gap: 10 }}>{Array.from({ length: n }, (_, i) => <Skel key={i} h={h} w={`${92 - i * 9}%`} />)}</div>;
}

/** Popover anchored under its trigger; closes on outside click / Escape. */
export function Popover({ open, onClose, anchor, children, align = "left", width }: {
  open: boolean; onClose: () => void; anchor: React.RefObject<HTMLElement>; children: ReactNode; align?: "left" | "right"; width?: number;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [pos, setPos] = useState<{ x: number; y: number }>({ x: 0, y: 0 });
  useLayoutEffect(() => {
    if (!open || !anchor.current) return;
    const r = anchor.current.getBoundingClientRect();
    setPos({ x: align === "left" ? r.left : r.right, y: r.bottom + 6 });
  }, [open]);
  useEffect(() => {
    if (!open) return;
    const k = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    const m = (e: MouseEvent) => { if (!ref.current?.contains(e.target as Node) && !anchor.current?.contains(e.target as Node)) onClose(); };
    window.addEventListener("keydown", k); window.addEventListener("mousedown", m);
    return () => { window.removeEventListener("keydown", k); window.removeEventListener("mousedown", m); };
  }, [open]);
  if (!open) return null;
  const style: React.CSSProperties = align === "left" ? { left: pos.x, top: pos.y, width } : { left: Math.max(8, pos.x - (width || 280)), top: pos.y, width };
  return createPortal(<div ref={ref} className="pop" style={{ position: "fixed", ...style }}>{children}</div>, document.body);
}

export function useClock(ms = 1000) {
  const [t, setT] = useState(Date.now());
  useEffect(() => { const i = setInterval(() => setT(Date.now()), ms); return () => clearInterval(i); }, [ms]);
  return t;
}

export const COIN_COLORS: Record<string, string> = { BTC: "#f2a33a", ETH: "#8c9eff", SOL: "#b07cff", BNB: "#f0c419", DOGE: "#c9a94f" };
export function CoinIcon({ c, size = 24 }: { c: string; size?: number }) {
  return <span className="cicon" style={{ background: COIN_COLORS[c] || "#6b7686", width: size, height: size, fontSize: size * 0.42 }}>{c[0]}</span>;
}
