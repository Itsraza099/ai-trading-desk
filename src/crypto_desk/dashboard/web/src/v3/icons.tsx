// A small, consistent stroke icon set (24px grid, 1.75 stroke, round joins) drawn for this dashboard.
import type { SVGProps } from "react";

type P = SVGProps<SVGSVGElement>;
const base = (d: React.ReactNode) => (p: P) => (
  <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.75} strokeLinecap="round" strokeLinejoin="round" aria-hidden {...p}>{d}</svg>
);

export const I = {
  terminal: base(<><path d="M3 3v18h18" /><path d="M7 15l4-5 3 3 5-6" /></>),
  desk: base(<><circle cx="5" cy="12" r="2.2" /><circle cx="19" cy="6" r="2.2" /><circle cx="19" cy="18" r="2.2" /><circle cx="12" cy="12" r="2.2" /><path d="M7.2 12h2.6M14 11l3.2-3.6M14 13l3.2 3.6" /></>),
  trades: base(<><path d="M4 7h13l-3-3M20 17H7l3 3" /></>),
  ai: base(<><path d="M12 3l1.8 4.6L18.5 9l-4.7 1.6L12 15l-1.8-4.4L5.5 9l4.7-1.4z" /><path d="M18 15l.8 2.2L21 18l-2.2.8L18 21l-.8-2.2L15 18l2.2-.8z" /></>),
  results: base(<><path d="M4 20V10M10 20V4M16 20v-7M22 20H2" /></>),
  help: base(<><circle cx="12" cy="12" r="9" /><path d="M9.6 9.3a2.5 2.5 0 014.8.9c0 1.7-2.4 2.1-2.4 3.6" /><path d="M12 17h.01" /></>),
  chev: base(<path d="M6 9l6 6 6-6" />),
  right: base(<path d="M9 6l6 6-6 6" />),
  search: base(<><circle cx="11" cy="11" r="7" /><path d="M20 20l-3.5-3.5" /></>),
  clock: base(<><circle cx="12" cy="12" r="9" /><path d="M12 7v5l3 2" /></>),
  bell: base(<><path d="M6 8a6 6 0 1112 0c0 7 3 8 3 8H3s3-1 3-8" /><path d="M10.3 21a1.9 1.9 0 003.4 0" /></>),
  news: base(<><path d="M4 5h13v14H6a2 2 0 01-2-2z" /><path d="M17 9h3v8a2 2 0 01-2 2" /><path d="M8 9h5M8 13h5M8 16h3" /></>),
  shield: base(<><path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z" /><path d="M9 12l2 2 4-4" /></>),
  target: base(<><circle cx="12" cy="12" r="9" /><circle cx="12" cy="12" r="5" /><circle cx="12" cy="12" r="1" /></>),
  layers: base(<><path d="M12 3l9 5-9 5-9-5z" /><path d="M3 13l9 5 9-5" /></>),
  eye: base(<><path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z" /><circle cx="12" cy="12" r="3" /></>),
  flag: base(<><path d="M5 21V4M5 4h11l-2 4 2 4H5" /></>),
  wave: base(<path d="M2 12c2.5 0 2.5-6 5-6s2.5 12 5 12 2.5-12 5-12 2.5 6 5 6" />),
  range: base(<><path d="M3 6h18M3 18h18" strokeDasharray="2 3" /><path d="M5 14l3-5 3 4 3-5 3 4 2-2" /></>),
  info: base(<><circle cx="12" cy="12" r="9" /><path d="M12 11v5M12 8h.01" /></>),
  alert: base(<><path d="M10.3 3.9L2.4 18a2 2 0 001.7 3h15.8a2 2 0 001.7-3L13.7 3.9a2 2 0 00-3.4 0z" /><path d="M12 9v4M12 17h.01" /></>),
  check: base(<path d="M5 12l5 5 9-10" />),
  x: base(<path d="M6 6l12 12M18 6L6 18" />),
  play: base(<path d="M7 4l13 8-13 8z" />),
  zap: base(<path d="M13 2L4 14h7l-1 8 9-12h-7z" />),
  wallet: base(<><rect x="3" y="6" width="18" height="14" rx="2" /><path d="M3 10h18M16 15h2" /></>),
  more: base(<><circle cx="5" cy="12" r="1" /><circle cx="12" cy="12" r="1" /><circle cx="19" cy="12" r="1" /></>),
  external: base(<><path d="M14 4h6v6M20 4l-9 9" /><path d="M18 14v5a1 1 0 01-1 1H5a1 1 0 01-1-1V7a1 1 0 011-1h5" /></>),
  logo: (p: P) => (
    <svg viewBox="0 0 28 28" aria-hidden {...p}>
      <rect x="1" y="1" width="26" height="26" rx="7" fill="#121a26" stroke="#263040" />
      <path d="M7 18l4.5-5 3.5 3 6-7" fill="none" stroke="#4f8cff" strokeWidth="2.2" strokeLinecap="round" strokeLinejoin="round" />
      <circle cx="21" cy="9" r="1.8" fill="#e3a948" />
    </svg>
  ),
};
export type IconName = keyof typeof I;
