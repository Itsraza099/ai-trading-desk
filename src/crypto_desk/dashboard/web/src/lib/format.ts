export const TZ = "Europe/London";
const nf = (d: number) => new Intl.NumberFormat("en-GB", { minimumFractionDigits: d, maximumFractionDigits: d });
export const n0 = nf(0), n1 = nf(1), n2 = nf(2), n3 = nf(3), n4 = nf(4);
export const money = (x?: number | null) => (x == null ? "—" : n2.format(x));
export const signed = (x?: number | null, f = n2) =>
  x == null ? "—" : (x > 0 ? "+" : x < 0 ? "−" : "±") + f.format(Math.abs(x));
export const pct = (x?: number | null, f = n2) => (x == null ? "—" : signed(x, f) + "%");
export const cls = (x?: number | null) => (x == null ? "mut" : x > 0 ? "pos" : x < 0 ? "neg" : "mut");
export const px = (x?: number | null) =>
  x == null ? "—" : x >= 1000 ? n1.format(x) : x >= 10 ? n2.format(x) : n4.format(x);
export const tLondon = (ms?: number | null, o: Intl.DateTimeFormatOptions = { hour: "2-digit", minute: "2-digit" }) =>
  ms ? new Intl.DateTimeFormat("en-GB", { timeZone: TZ, ...o }).format(new Date(ms)) : "—";
export const dLondon = (ms?: number | null) => tLondon(ms, { day: "2-digit", month: "short", hour: "2-digit", minute: "2-digit" });
export const ago = (ms?: number | null) => {
  if (!ms) return "never";
  const s = Math.max(0, (Date.now() - ms) / 1000);
  if (s < 90) return `${Math.round(s)}s ago`;
  if (s < 5400) return `${Math.round(s / 60)}m ago`;
  if (s < 172800) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
};
export const SETUP: Record<string, string> = {
  id_flush: "Liquidation flush", id_failed_break: "Failed breakout", id_pullback: "Trend pullback",
  id_asia_break: "Asia-range breakout", id_donchian4h: "4h breakout", id_range: "Range bounce (experimental)",
};
export const fundPct = (x?: number | null) => (x == null ? "—" : signed(x * 100, n4) + "%");

/** Fallback account colours (same as the server's) so charts never get an undefined colour before /api/overview lands. */
export const ACCT_COLORS: Record<string, string> = { id_plain: "#8a9bb0", id_ai: "#d6a54a", main_sma200: "#7fa68e", fast_sma50: "#c07f63", ai_sma200: "#b9ab86", hold_btc: "#6d7480" };
ACCT_COLORS.id_aggr = "#c46a8c";
ACCT_COLORS.id_range = "#5b9bd5";
/** Short and long names for the intraday accounts. */
export const acctShort = (a: string) => (a === "id_range" ? "RNG" : a === "id_aggr" ? "AI 3%" : a === "id_ai" ? "AI" : "R");
export const acctName = (a: string) => (a === "id_range" ? "Range (AI) · experimental" : a === "id_aggr" ? "AI · 3% risk" : a === "id_ai" ? "With AI" : "Rules only");
