// v3 Help: how the bot works, the accounts, the setups, the safety limits, and a searchable plain-English glossary.
import { useState } from "react";
import { Badge, Card, GLOSSARY, Icon } from "./ui";

const MORE: Record<string, [string, string]> = {
  perp: ["Perpetual future (perp)", "A futures contract with no expiry date. It tracks the coin's price and lets you go long or short with leverage. Funding keeps it close to the spot price."],
  long: ["Long / short", "Long makes money if price goes up; short makes money if price goes down."],
  leverage: ["Leverage", "Trading a bigger position than your cash, e.g. 5× means $100 controls $500. It doesn't change how much the bot risks per trade (the stop does), but it brings liquidation closer."],
  liquidation: ["Liquidation", "If a leveraged position loses almost all of its margin, the exchange closes it by force. The bot's stop always sits well before that point."],
  stop: ["Stop", "The price where a losing trade is closed automatically. The distance to the stop decides the position size so a stop-out loses exactly the planned risk."],
  trail: ["Trailing stop", "A stop that follows price as the trade goes your way, locking in profit while letting a winner run."],
  breakeven: ["Breakeven stop", "After half the position is taken at the first target, the stop moves to the entry price, so the rest can't turn into a loss (apart from fees)."],
  maker: ["Maker / taker fees", "A limit order that waits in the order book pays the low maker fee; an order that takes the price immediately pays the higher taker fee. The bot enters with maker limit orders."],
  oi: ["Open interest (OI)", "The total size of all open futures positions. Rising OI with a move means new money is joining it; falling OI means positions are closing."],
  vwap: ["VWAP", "Volume-weighted average price for the day: where most of the day's trading happened. Often acts as a magnet or a level."],
  rsi: ["RSI", "Relative Strength Index, 0–100. Above 70 means price has risen fast (stretched); below 30 means it has fallen fast."],
  ema: ["EMA / moving average", "The average price over the last N candles, weighted toward recent ones. Used to judge trend direction."],
  adx: ["ADX", "Measures how strong a trend is (not its direction). Low ADX means price is moving sideways, which is when ranges work best."],
  veto: ["Veto", "The Chart Analyst rejecting a setup. Vetoes are scored afterwards on what the rules account made on the same setup."],
  shadow: ["Shadow scoring", "Every setup the scanner sees, traded or not, is replayed on real prices afterwards, so filters and vetoes can be judged fairly."],
  pf: ["Profit factor", GLOSSARY.profit_factor?.[1] || ""],
  kill: ["Kill switch", "If an account falls 15% from its peak, it closes everything and stops until reset by hand."],
  regime: ["Regime filter", "A simple rule that skips setups in conditions where they have historically lost, e.g. very low volume."],
  levels: ["Level strength (1–3)", "How many times price turned at a level on the 1h and 4h charts, plus whether it was one of the week's busiest prices. 3 is strongest."],
};
const ALL = { ...GLOSSARY, ...MORE };

const FLOW: [string, string, string][] = [
  ["target", "Scanner", "Every 15 minutes it checks BTC, ETH, SOL, BNB and DOGE for the bot's setups, using closed candles only."],
  ["layers", "Market brief", "Builds a fact sheet: trend on 15m/1h/4h, support and resistance, volatility, funding, open interest, BTC's move, news, upcoming macro events, and the setup's track record."],
  ["ai", "Chart Analyst (AI)", "Looks at the 4h, 1h and 15m charts plus the brief, and approves, vetoes, tightens the stop or cuts the size. It can never add risk."],
  ["ai", "Risk Challenger (AI)", "Argues against every approved trade. A serious objection blocks it."],
  ["shield", "Risk layer (code)", "Sizes the trade so a stop-out loses 1% of the account, and enforces every limit below. It has the final word."],
  ["zap", "Executor", "Places a maker limit order in the paper simulator, with real Hyperliquid prices, fees and funding."],
  ["clock", "Trade Manager (AI)", "Checks open AI positions hourly: hold, tighten the stop or exit early."],
  ["flag", "Reviewer and Strategist (AI)", "Explain each closed trade and propose lessons and skip-rules. Nothing changes until the owner approves it, and every rule is backtested first."],
];

export default function Help() {
  const [q, setQ] = useState("");
  const terms = Object.entries(ALL).filter(([, [t, d]]) => !q || (t + " " + d).toLowerCase().includes(q.toLowerCase()))
    .sort((a, b) => a[1][0].localeCompare(b[1][0]));
  return (
    <div className="v3page helppage">
      <div className="paper-note"><Icon n="shield" /><div><b>Paper trading only.</b> Every trade here is simulated with real prices, fees and funding. No real money is used, and nothing on this dashboard is financial advice.
        In the UK, crypto derivatives (including perpetual futures) can't be sold to retail customers, and leveraged trading can lose more than you expect.</div></div>

      <div className="help-grid">
        <Card title="How the bot works" icon="desk" bodyClass="">
          <ol className="steps vflow">{FLOW.map(([ic, t, d], i) => (
            <li key={i} className={ic === "ai" ? "ai" : ""}><span className="dot"><Icon n={ic as any} /></span>
              <div><div className="sh"><b>{t}</b></div><div className="sb">{d}</div></div></li>))}</ol>
        </Card>

        <div className="help-col">
          <Card title="The accounts" icon="wallet" bodyClass="body">
            <dl className="defs">
              <dt><i className="adot" style={{ background: "#8a96a8" }} />Rules only</dt><dd>Takes every setup that passes the risk limits, no AI. The baseline.</dd>
              <dt><i className="adot" style={{ background: "#e3a948" }} />With AI</dt><dd>Same setups and the same 1% risk, but the AI can veto or trim each one. If it beats Rules only over ~50 trades, the AI is adding value.</dd>
              <dt><i className="adot" style={{ background: "#d0709a" }} />AI · 3% risk</dt><dd>Copies the AI account's decisions at three times the risk, up to 10×. Shows what more aggressive sizing would do.</dd>
              <dt><i className="adot" style={{ background: "#4f8cff" }} />Range (AI) <Badge t="exp">EXPERIMENTAL</Badge></dt><dd>Trades bounces between strong support and resistance, only when the AI approves. The rules-only version lost money in the 2020–2026 test, so it's kept apart from the comparison.</dd>
            </dl>
          </Card>
          <Card title="The setups" icon="target" bodyClass="body">
            <dl className="defs">
              <dt>Liquidation flush (BTC)</dt><dd>A sudden, huge 15-minute candle on heavy volume, usually forced selling or buying. The bot fades it, in the direction of the bigger trend.</dd>
              <dt>4h breakout (all 5 coins)</dt><dd>A 4-hour close beyond the last 55 four-hour candles, in the trend direction. Held up to 3 days, trailing the stop.</dd>
              <dt>Range bounce (Range account)</dt><dd>Price rejects a strength-3 level with room to the opposite side. Half off mid-range, the rest near the far level, out at once if the level breaks.</dd>
            </dl>
          </Card>
          <Card title="Safety limits" icon="shield" bodyClass="body">
            <ul className="limits">
              <li><b>1%</b> of the account lost if a stop is hit (3% on AI · 3% risk)</li>
              <li><b>5×</b> leverage at most (10× on AI · 3% risk); stop always well before liquidation</li>
              <li><b>4</b> open positions at most, one per coin</li>
              <li><b>−3%</b> in a day: no new trades until tomorrow</li>
              <li><b>−8%</b> in a week: no new trades until next week (−20% on AI · 3% risk)</li>
              <li><b>−15%</b> from the peak: kill switch closes everything (−35% on AI · 3% risk)</li>
              <li>No new trades 15 minutes around big US data releases; news scored 4+ blocks trades against it, 6+ closes them</li>
              <li>AI spending capped at <b>$10 a month</b></li>
            </ul>
          </Card>
        </div>
      </div>

      <Card title="Glossary" icon="help" sub="the same explanations appear when you hover a dotted-underlined word"
        right={<input className="search3" placeholder="Search terms…" value={q} onChange={(e) => setQ(e.target.value)} aria-label="Search glossary" />} bodyClass="body">
        <dl className="gloss">{terms.map(([k, [t, d]]) => <div key={k}><dt>{t}</dt><dd>{d}</dd></div>)}</dl>
        {!terms.length && <div className="tx3">No term matches “{q}”.</div>}
      </Card>
    </div>
  );
}
