import { useCallback, useEffect, useRef, useState } from "react";

/** Static demo build (GitHub Pages): every /api/... answer is a pre-exported JSON file, no server. */
export const STATIC = (import.meta as any).env?.VITE_STATIC === "1";
export const staticKey = (path: string) => path.replace(/^\/api\//, "").replace(/[^A-Za-z0-9]+/g, "_");
export const chartUrl = (name: string) => (STATIC ? "./charts/" : "/charts/") + encodeURIComponent(name);

export async function api<T = any>(path: string): Promise<T> {
  if (STATIC) {
    if (path.startsWith("/api/history")) return { candles: [], source: "demo", done: true } as T;
    const r = await fetch(`./demo-data/${staticKey(path)}.json`);
    if (!r.ok) throw new Error(`${path}: not in the static demo`);
    return r.json();
  }
  const r = await fetch(path, { cache: "no-store" });
  if (!r.ok) throw new Error(`${path}: ${r.status}`);
  return r.json();
}

/** Poll a JSON endpoint. Keeps the last good value on errors; `error` says what went wrong. */
export function usePoll<T = any>(path: string | null, ms = 30000) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const alive = useRef(true);
  const load = useCallback(async () => {
    if (!path) return;
    try {
      const d = await api<T>(path);
      if (alive.current) { setData(d); setError(null); }
    } catch (e: any) {
      if (alive.current) setError(String(e.message || e));
    } finally {
      if (alive.current) setLoading(false);
    }
  }, [path]);
  useEffect(() => {
    alive.current = true; setLoading(true); load();
    const t = setInterval(load, ms);
    return () => { alive.current = false; clearInterval(t); };
  }, [load, ms]);
  return { data, error, loading, reload: load };
}
