import { AnimatePresence, motion } from "motion/react";
import { useCallback, useEffect, useState } from "react";
import { createRoot } from "react-dom/client";
import { Palette, Toast, Toasts, useDecisionToasts } from "./components/shell";
import { usePoll } from "./lib/api";
import "./styles.css";
import "./v3/tokens.css";
import { MobileTabs, Nav, NAV, TopBar, useMids } from "./v3/Shell";
import Terminal from "./v3/Terminal";
import AgentDesk from "./v3/AgentDesk";
import Trades from "./v3/Trades";
import AIPage from "./v3/AIPage";
import Results from "./v3/Results";
import Help from "./v3/Help";

const ALIASES: Record<string, string> = { overview: "terminal", markets: "terminal", decisions: "trades", replay: "trades", learning: "ai", analytics: "results" };

function parseHash() {
  const [raw, arg] = (location.hash.slice(1) || "terminal").split("/");
  const p = ALIASES[raw] || raw;
  return { page: NAV.some((x) => x.id === p) ? p : "terminal", arg: arg || null };
}

function App() {
  const [{ page, arg }, setRoute] = useState(parseHash);
  const [palette, setPalette] = useState(false);
  const [toasts, setToasts] = useState<Toast[]>([]);
  const { data: ov } = usePoll<any>("/api/overview", 10000);
  const { data: markets } = usePoll<any>("/api/markets", 60000);
  const { data: agents } = usePoll<any>("/api/agents", 30000);
  const { data: trades } = usePoll<any[]>("/api/trades", 60000);
  const coins: string[] = ov?.coins || ["BTC", "ETH", "SOL", "BNB", "DOGE"];
  const [coin, setCoin] = useState<string>(() => localStorage.getItem("coin") || "BTC");
  const [acct, setAcct] = useState<string>(() => localStorage.getItem("acct") || "all");
  const { mids, flash } = useMids(coins, !!ov && !ov.demo);   // demo data must not mix with live prices
  useEffect(() => { localStorage.setItem("coin", coin); }, [coin]);
  useEffect(() => { localStorage.setItem("acct", acct); }, [acct]);

  const go = useCallback((p: string, a?: string) => {
    const id = ALIASES[p] || p;
    if (id === "terminal" && a) setCoin(a);
    location.hash = a && id !== "terminal" ? `${id}/${a}` : id;
  }, []);
  useEffect(() => {
    const h = () => setRoute(parseHash());
    window.addEventListener("hashchange", h);
    return () => window.removeEventListener("hashchange", h);
  }, []);
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === "k") { e.preventDefault(); setPalette((x) => !x); return; }
      const tag = (e.target as HTMLElement)?.tagName;
      if (tag === "INPUT" || tag === "TEXTAREA" || e.metaKey || e.ctrlKey || e.altKey) return;
      const p = NAV.find((x) => x.key === e.key);
      if (p) go(p.id);
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, [go]);
  useEffect(() => {
    const t = NAV.find((x) => x.id === page)?.title;
    const p = mids[coin];
    document.title = page === "terminal" && p ? `${coin} ${p >= 1000 ? p.toFixed(0) : p} · crypto-desk` : `${t} · crypto-desk`;
  }, [page, coin, mids[coin]]);

  const push = useCallback((t: Omit<Toast, "id">) => {
    const id = Date.now() + Math.random();
    setToasts((x) => [...x.slice(-3), { ...t, id }]);
    setTimeout(() => setToasts((x) => x.filter((y) => y.id !== id)), 7000);
  }, []);
  useDecisionToasts(agents?.recent, push);

  return (
    <div className="v3">
      <Nav page={page} go={go} />
      <div className="v3-main">
        <TopBar coins={coins} coin={coin} setCoin={setCoin} markets={markets} ov={ov} acct={acct} setAcct={setAcct}
                mids={mids} flash={flash} onSearch={() => setPalette(true)} />
        <div className="v3-page">
          <AnimatePresence mode="wait">
            <motion.div key={page} initial={{ opacity: 0, y: 4 }} animate={{ opacity: 1, y: 0 }} exit={{ opacity: 0 }} transition={{ duration: 0.16 }}
                        className={["terminal", "desk", "trades", "ai", "results", "help"].includes(page) ? "" : "legacy"}>
              {page === "terminal" && <Terminal coin={coin} setCoin={setCoin} ov={ov} acct={acct} mids={mids} go={go} />}
              {page === "desk" && <AgentDesk />}
              {page === "trades" && <Trades arg={arg} go={go} />}
              {page === "results" && <Results />}
              {page === "help" && <Help />}
              {page === "ai" && <AIPage ov={ov} />}
            </motion.div>
          </AnimatePresence>
        </div>
      </div>
      <MobileTabs page={page} go={go} />
      <Palette open={palette} onClose={() => setPalette(false)} go={go} trades={trades || []} decisions={agents?.recent || []} />
      <Toasts items={toasts} dismiss={(id) => setToasts((x) => x.filter((y) => y.id !== id))} />
    </div>
  );
}

createRoot(document.getElementById("root")!).render(<App />);
