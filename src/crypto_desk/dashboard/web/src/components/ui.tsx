import { animate, motion } from "motion/react";
import { ReactNode, useEffect, useRef, useState } from "react";
import { cls } from "../lib/format";

export function Panel({ label, right, children, className = "", hint }: {
  label?: ReactNode; right?: ReactNode; children: ReactNode; className?: string; hint?: ReactNode;
}) {
  return (
    <section className={`panel ${className}`}>
      {(label || right) && (
        <div className="ph">
          {label && <span className="label">{label}</span>}
          {hint && <span className="hint">{hint}</span>}
          {right && <div className="right">{right}</div>}
        </div>
      )}
      <div className="pb">{children}</div>
    </section>
  );
}

/** Number that eases to its new value and flashes when it changes. */
export function Num({ value, format, className = "" }: { value: number | null | undefined; format: (x: number) => string; className?: string }) {
  const ref = useRef<HTMLSpanElement>(null);
  const prev = useRef<number | null>(null);
  useEffect(() => {
    const el = ref.current;
    if (!el || value == null) return;
    const from = prev.current ?? value;
    prev.current = value;
    if (from === value) { el.textContent = format(value); return; }
    el.animate([{ backgroundColor: "rgba(217,164,74,.18)" }, { backgroundColor: "transparent" }], { duration: 1100, easing: "ease-out" });
    const c = animate(from, value, { duration: 0.7, ease: [0.2, 0.7, 0.2, 1], onUpdate: (v) => { el.textContent = format(v); } });
    return () => c.stop();
  }, [value, format]);
  return <span ref={ref} className={`num ${className}`}>{value == null ? "—" : format(value)}</span>;
}

export function Spark({ values, color, w = 120, h = 34 }: { values: number[]; color: string; w?: number; h?: number }) {
  if (!values || values.length < 2)
    return <svg width="100%" height={h} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" style={{ display: "block", maxWidth: w }}><line x1="0" y1={h / 2} x2={w} y2={h / 2} stroke="var(--hair-3)" strokeDasharray="2 3" /></svg>;
  const lo = Math.min(...values), hi = Math.max(...values), span = hi - lo || 1;
  const pts = values.map((v, i) => [(i / (values.length - 1)) * (w - 2) + 1, h - 3 - ((v - lo) / span) * (h - 6)]);
  const d = pts.map((p, i) => `${i ? "L" : "M"}${p[0].toFixed(1)},${p[1].toFixed(1)}`).join("");
  const area = `${d}L${pts[pts.length - 1][0]},${h}L${pts[0][0]},${h}Z`;
  const id = `g${color.replace("#", "")}`;
  return (
    <svg width="100%" height={h} viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" style={{ display: "block", maxWidth: w }}>
      <defs><linearGradient id={id} x1="0" x2="0" y1="0" y2="1"><stop offset="0" stopColor={color} stopOpacity=".18" /><stop offset="1" stopColor={color} stopOpacity="0" /></linearGradient></defs>
      <path d={area} fill={`url(#${id})`} />
      <path d={d} fill="none" stroke={color} strokeWidth="1.5" strokeLinejoin="round" vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

export function Empty({ title, children }: { title: string; children?: ReactNode }) {
  return <div className="empty"><div className="t">{title}</div><div className="num">{children}</div></div>;
}

export function Skel({ h = 14, w = "100%", style }: { h?: number; w?: number | string; style?: any }) {
  return <div className="sk" style={{ height: h, width: w, ...style }} />;
}

export function Seg<T extends string>({ value, options, onChange }: { value: T; options: [T, string][]; onChange: (v: T) => void }) {
  return (
    <div className="seg">
      {options.map(([v, l]) => <button key={v} className={v === value ? "on" : ""} onClick={() => onChange(v)}>{l}</button>)}
    </div>
  );
}

export const Side = ({ side }: { side?: string | null }) => side ? <span className={`side ${side}`}>{side.toUpperCase()}</span> : null;
export const SignedNum = ({ v, f }: { v?: number | null; f: (x: number) => string }) =>
  <span className={`num ${cls(v)}`}>{v == null ? "—" : f(v)}</span>;

/** Horizontal bar centred on zero, for signed values (funding, imbalance, OI change). */
export function CenterBar({ value, max, posColor = "var(--pos)", negColor = "var(--neg)" }: { value?: number | null; max: number; posColor?: string; negColor?: string }) {
  const v = Math.max(-1, Math.min(1, (value ?? 0) / max));
  const style = v >= 0 ? { left: "50%", width: `${v * 50}%`, background: posColor } : { right: "50%", width: `${-v * 50}%`, background: negColor };
  return <div className="ctrbar"><motion.i layout style={style as any} /></div>;
}

export function Lightbox({ src, onClose }: { src: string | null; onClose: () => void }) {
  if (!src) return null;
  return <div className="lightbox" onClick={onClose}><img src={src} alt="Chart the AI saw" /></div>;
}

export function useClock() {
  const [t, setT] = useState(Date.now());
  useEffect(() => { const i = setInterval(() => setT(Date.now()), 1000); return () => clearInterval(i); }, []);
  return t;
}
