import { createChart, CrosshairMode, IChartApi, ISeriesApi, LineStyle, UTCTimestamp } from "lightweight-charts";
import { useEffect, useRef, useState } from "react";
import { dLondon, px, tLondon } from "../lib/format";

const C = { pos: "#3bb67f", neg: "#e5544c", acc: "#d9a44a", t2: "#aab0b9", muted: "#6d7480", hair: "#1b1f25", hair2: "#262b33" };

export function baseOpts(extra: any = {}) {
  return {
    layout: { background: { color: "transparent" }, textColor: C.muted, fontFamily: "Geist Mono, monospace", fontSize: 11 },
    grid: { vertLines: { color: "rgba(255,255,255,0.022)" }, horzLines: { color: "rgba(255,255,255,0.032)" } },
    crosshair: { mode: CrosshairMode.Normal, vertLine: { color: C.hair2, labelBackgroundColor: "#1c2026" },
                 horzLine: { color: C.hair2, labelBackgroundColor: "#1c2026" } },
    timeScale: { borderColor: C.hair, timeVisible: true, secondsVisible: false,
                 tickMarkFormatter: (t: number, type: number) => tLondon(t * 1000, type < 3 ? { day: "2-digit", month: "short" } : undefined) },
    localization: { timeFormatter: (t: number) => dLondon(t * 1000), priceFormatter: (p: number) => px(p) },
    rightPriceScale: { borderColor: C.hair }, ...extra,
  };
}

function useChart(el: React.RefObject<HTMLDivElement>, opts: any) {
  const chart = useRef<IChartApi | null>(null);
  useEffect(() => {
    if (!el.current) return;
    const ch = createChart(el.current, baseOpts(opts));
    chart.current = ch;
    const ro = new ResizeObserver(() => el.current && ch.applyOptions({ width: el.current.clientWidth, height: el.current.clientHeight }));
    ro.observe(el.current);
    return () => { ro.disconnect(); ch.remove(); chart.current = null; };
  }, []);
  return chart;
}

export type Line = { id: string; color: string; data: [number, number][]; dashed?: boolean; area?: boolean; visible?: boolean; width?: number };

/** Several line series on one scale (values already in the same unit). */
export function Lines({ lines, height = 300, format }: { lines: Line[]; height?: number; format?: (v: number) => string }) {
  const el = useRef<HTMLDivElement>(null);
  const chart = useChart(el, format ? { localization: { timeFormatter: (t: number) => dLondon(t * 1000), priceFormatter: format } } : {});
  const series = useRef<Record<string, ISeriesApi<any>>>({});
  useEffect(() => {
    const ch = chart.current;
    if (!ch) return;
    for (const l of lines) {
      let s = series.current[l.id];
      if (!s) {
        s = l.area
          ? ch.addAreaSeries({ lineColor: l.color, topColor: l.color + "33", bottomColor: l.color + "00", lineWidth: 1, priceLineVisible: false, lastValueVisible: false })
          : ch.addLineSeries({ color: l.color, lineWidth: (l.width ?? (l.dashed ? 1 : 2)) as any, lineStyle: l.dashed ? LineStyle.Dashed : LineStyle.Solid,
                               priceLineVisible: false, lastValueVisible: !l.dashed, crosshairMarkerRadius: 3 });
        series.current[l.id] = s;
      }
      const seen = new Set<number>();
      const pts = l.data.map(([t, v]) => ({ time: Math.floor(t / 1000) as UTCTimestamp, value: v }))
        .filter((p) => (seen.has(p.time) ? false : (seen.add(p.time), true))).sort((a, b) => a.time - b.time);
      s.setData(pts);
      s.applyOptions({ visible: l.visible !== false });
    }
    ch.timeScale().fitContent();
  }, [lines]);
  return <div ref={el} className="chart" style={{ height }} />;
}

export type Marker = { time: number; position: "aboveBar" | "belowBar" | "inBar"; color: string; shape: "arrowUp" | "arrowDown" | "circle" | "square"; text?: string };
export type PLine = { price: number; color: string; title: string; style?: "solid" | "dashed" | "dotted" };

export type Band = { top: number; bottom: number; valid?: boolean };
export type Older = (before: number) => Promise<{ candles: number[][]; done: boolean }>;

/** Candlestick chart. With `loadOlder`, scrolling left pages in older candles until the start of history
 *  (server: Hyperliquid, then Binance for anything older). Live updates from `candles` are merged in. */
export function Candles({ candles, markers = [], lines = [], height = 520, fitKey, onReady, loadOlder, bands = [], live }: {
  candles: number[][]; markers?: Marker[]; lines?: PLine[]; height?: number | string; fitKey?: string;
  onReady?: (api: IChartApi) => void; loadOlder?: Older; bands?: Band[]; live?: number[] | null;
}) {
  const [rects, setRects] = useState<{ y: number; h: number; valid?: boolean; r: number }[]>([]);
  const bandsRef = useRef<Band[]>(bands);
  bandsRef.current = bands;
  const el = useRef<HTMLDivElement>(null);
  const chart = useChart(el, {});
  const s = useRef<{ c?: ISeriesApi<"Candlestick">; v?: ISeriesApi<"Histogram">; lines: any[]; key?: string;
                     rows: Map<number, number[]>; busy: boolean; done: boolean; older?: Older; live?: number[] | null }>({ lines: [], rows: new Map(), busy: false, done: false });
  const [state, setState] = useState<"idle" | "loading" | "start">("idle");
  s.current.older = loadOlder;

  const paint = (shiftBy = 0) => {
    const ch = chart.current, st = s.current;
    if (!ch || !st.c) return;
    const rows = [...st.rows.values()].sort((a, b) => a[0] - b[0]);
    const range = shiftBy ? ch.timeScale().getVisibleLogicalRange() : null;
    st.c.setData(rows.map((c) => ({ time: (c[0] / 1000) as UTCTimestamp, open: c[1], high: c[2], low: c[3], close: c[4] })));
    st.v!.setData(rows.map((c) => ({ time: (c[0] / 1000) as UTCTimestamp, value: c[5], color: c[4] >= c[1] ? "rgba(59,182,127,.22)" : "rgba(229,84,76,.22)" })));
    if (range) ch.timeScale().setVisibleLogicalRange({ from: range.from + shiftBy, to: range.to + shiftBy });
  };

  const placeBands = () => {
    const c = s.current.c, ch = chart.current;
    if (!c || !ch) return;
    const r = ch.priceScale("right").width();
    const out = bandsRef.current.map((b) => {
      const a = c.priceToCoordinate(b.top), z = c.priceToCoordinate(b.bottom);
      return a == null || z == null ? null : { y: Math.min(a, z), h: Math.abs(z - a), valid: b.valid, r };
    }).filter(Boolean) as { y: number; h: number; valid?: boolean; r: number }[];
    setRects((r) => (JSON.stringify(r) === JSON.stringify(out) ? r : out));
  };
  useEffect(() => {   // price scale moves with scrolling/autoscale: re-place the bands a few times a second
    const t = setInterval(placeBands, 250);
    return () => clearInterval(t);
  }, []);

  const fetchOlder = async () => {
    const st = s.current;
    if (st.busy || st.done || !st.older || !st.rows.size) return;
    st.busy = true; setState("loading");
    const key = st.key;
    try {
      const first = Math.min(...st.rows.keys());
      const r = await st.older(first);
      if (key !== st.key) return;                       // coin/timeframe changed while loading
      const before = st.rows.size;
      for (const c of r.candles) if (!st.rows.has(c[0])) st.rows.set(c[0], c);
      const added = st.rows.size - before;
      if (added) paint(added);
      if (r.done || !added) { st.done = true; setState("start"); } else setState("idle");
    } catch { setState("idle"); }
    finally { st.busy = false; }
  };

  useEffect(() => {
    const ch = chart.current;
    if (!ch) return;
    const h = (r: any) => { if (r && r.from < 60) fetchOlder(); };
    ch.timeScale().subscribeVisibleLogicalRangeChange(h);
    return () => ch.timeScale().unsubscribeVisibleLogicalRangeChange(h);
  }, []);

  useEffect(() => {
    const ch = chart.current;
    if (!ch) return;
    const st = s.current;
    if (!st.c) {
      st.c = ch.addCandlestickSeries({ upColor: C.pos, downColor: C.neg, borderVisible: false, wickUpColor: C.pos, wickDownColor: C.neg, priceLineColor: C.t2 });
      st.v = ch.addHistogramSeries({ priceScaleId: "vol", priceFormat: { type: "volume" }, lastValueVisible: false, priceLineVisible: false });
      ch.priceScale("vol").applyOptions({ scaleMargins: { top: 0.86, bottom: 0 } });
      onReady?.(ch);
    }
    const fresh = fitKey !== st.key;
    if (fresh) { st.rows = new Map(); st.done = false; st.busy = false; setState("idle"); }
    for (const c of candles) st.rows.set(c[0], c);
    const lv = st.live;                                  // the polled data must not roll back the live candle
    if (lv && st.rows.size && lv[0] >= Math.max(...st.rows.keys())) st.rows.set(lv[0], lv);
    paint();
    const t0 = st.rows.size ? Math.min(...st.rows.keys()) / 1000 : 0;
    st.c.setMarkers([...markers].filter((m) => m.time >= t0).sort((a, b) => a.time - b.time).map((m) => ({ ...m, time: m.time as UTCTimestamp })));
    st.lines.forEach((l) => st.c!.removePriceLine(l));
    st.lines = lines.map((l) => st.c!.createPriceLine({
      price: l.price, color: l.color, lineWidth: 1, axisLabelVisible: true, title: l.title,
      lineStyle: l.style === "dashed" ? LineStyle.Dashed : l.style === "dotted" ? LineStyle.Dotted : LineStyle.Solid }));
    if (fresh) { ch.timeScale().fitContent(); st.key = fitKey; }
  }, [candles, markers, lines, fitKey]);
  useEffect(() => {   // live tick: update (or append) just the forming candle, no full redraw
    const st = s.current;
    st.live = live;
    if (!live || !st.c || !st.rows.size) return;
    const lastTs = Math.max(...st.rows.keys());
    if (live[0] < lastTs) return;
    st.rows.set(live[0], live);
    const t = (live[0] / 1000) as UTCTimestamp;
    st.c.update({ time: t, open: live[1], high: live[2], low: live[3], close: live[4] });
    st.v?.update({ time: t, value: live[5], color: live[4] >= live[1] ? "rgba(59,182,127,.22)" : "rgba(229,84,76,.22)" });
  }, [live]);
  return (
    <div style={{ position: "relative", height: typeof height === "string" ? height : undefined }}>
      <div ref={el} className="chart" style={{ height }} />
      {rects.map((r, i) => <div key={i} className={`chart-band ${r.valid ? "valid" : ""}`} style={{ top: r.y, height: r.h, right: r.r }} />)}
      {state !== "idle" && loadOlder && <div className={`chart-edge ${state}`}>{state === "loading" ? <><i className="spin" />Loading older candles…</> : "Start of available history"}</div>}
    </div>
  );
}

/** Histogram of R multiples for two series, bucketed. */
export function RHist({ a, b, colors }: { a: number[]; b: number[]; colors: [string, string] }) {
  const edges = [-1.5, -1, -0.5, 0, 0.5, 1, 1.5, 2, 3];
  const bucket = (xs: number[]) => edges.slice(0, -1).map((lo, i) => xs.filter((x) => x >= lo && (i === edges.length - 2 ? true : x < edges[i + 1])).length);
  const ha = bucket(a), hb = bucket(b), max = Math.max(1, ...ha, ...hb);
  return (
    <div>
      <div className="hist">
        {ha.map((n, i) => (
          <div key={i} title={`${edges[i]}R to ${edges[i + 1]}R: ${n} / ${hb[i]}`}>
            <div style={{ display: "flex", gap: 2, alignItems: "flex-end", height: "100%" }}>
              <i style={{ flex: 1, height: `${(n / max) * 100}%`, background: colors[0] }} />
              <i style={{ flex: 1, height: `${(hb[i] / max) * 100}%`, background: colors[1] }} />
            </div>
          </div>
        ))}
      </div>
      <div style={{ display: "flex", gap: 3, marginTop: 6 }}>
        {edges.slice(0, -1).map((e, i) => <div key={i} className="num mut" style={{ flex: 1, fontSize: 10, textAlign: "center",
          color: e < 0 ? "var(--neg)" : "var(--muted)" }}>{e > 0 ? "+" : ""}{e}R</div>)}
      </div>
    </div>
  );
}

/** Calendar heatmap of daily P&L (last ~16 weeks). */
export function Heat({ daily }: { daily: Record<string, number> }) {
  const days: { k: string; v: number | null }[] = [];
  const today = new Date(); today.setUTCHours(0, 0, 0, 0);
  const start = new Date(today); start.setUTCDate(start.getUTCDate() - 7 * 16 - ((today.getUTCDay() + 6) % 7));
  for (let d = new Date(start); d <= today; d.setUTCDate(d.getUTCDate() + 1)) {
    const k = d.toISOString().slice(0, 10);
    days.push({ k, v: k in daily ? daily[k] : null });
  }
  const max = Math.max(0.01, ...Object.values(daily).map((x) => Math.abs(x)));
  return (
    <div className="heat">
      {days.map((d) => {
        const a = d.v == null ? 0 : Math.min(1, Math.abs(d.v) / max);
        const bg = d.v == null ? undefined : d.v >= 0 ? `rgba(59,182,127,${0.18 + a * 0.75})` : `rgba(229,84,76,${0.18 + a * 0.75})`;
        return <i key={d.k} title={`${d.k}: ${d.v == null ? "no trades" : (d.v >= 0 ? "+" : "") + d.v.toFixed(2) + " USD"}`} style={bg ? { background: bg } : undefined} />;
      })}
    </div>
  );
}
