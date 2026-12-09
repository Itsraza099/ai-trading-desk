# crypto-desk

A **paper-trading** desk for crypto perpetuals on Hyperliquid public prices. It reads public market data, scans for
setups, lets AI agents review them, sizes trades through a hard-coded risk layer and fills them in a simulator.
**It never places real orders.** There is no exchange API key anywhere in the code or config; the feed builds an
unauthenticated public client only. Nothing here is financial advice. (UK: the FCA bans the sale of crypto
derivatives to retail consumers; this project only simulates them.)

It is designed to run 24/7 on a small Linux server (1 vCPU / 1 GB): see [Server](#server).

## What's running (December 2026)

| Part | What it does | When |
|---|---|---|
| Intraday desk (`intraday_desk.py`) | 4 paper accounts, long + short, leverage from risk sizing | full run 5 s after every 15m candle closes |
| Live checks (`intraday run`, live mode) | news screen, news exits, event-driven Trade Manager | every 2 minutes between runs |
| Real-time watcher (`watcher.py`) | fills, first targets, stops, trailing stops, kill switch, loss stops, the moment price gets there | always on |
| Daily desk (`daily_desk.py`) | daily trend-following benchmarks | hourly |
| Learning loop (`decision_review.py`, `learning.py`, `strategist.py`) | scores every decision, writes reviews and lessons, proposes and auto-applies tested skip-rules | every run, daily roll-up, weekly strategist |
| Self-healing (`health.py`, `watchdog.py`) | restarts missed/failed jobs, cleans up, alerts what it can't fix | every run and every 30 min |
| Dashboard | live trading terminal and everything above | always on, local only (SSH tunnel) |

## Dashboard

```bash
uv run crypto-desk dashboard          # http://127.0.0.1:8791 (local only, read-only)
uv run crypto-desk dashboard --demo   # same UI on seeded fake data (labelled DEMO), never touches data/
```

On the server it listens on 127.0.0.1 only; open it from the Mac or phone through an SSH tunnel
(e.g. `ssh -N -L 8791:127.0.0.1:8791 <user>@<server>`). Pages:

- **Terminal**: live candles (the forming candle streams from Hyperliquid's public websocket, new candles appear
  without a reload, with a Live / Connecting / Stale pill), support/resistance, range band, 4h breakout triggers,
  entries, exits, stops and orders; a dock with positions (live P&L), open orders, trade history, close calls and
  the agent log; a rail with "what's happening now", the setup radar, levels and scored news.
- **Agents**: the team as a flow (News Scout, Scanner, Level Reader, Market Brief, Chart Analyst, Risk Challenger,
  Risk Layer, Executor, Trade Manager, Reviewers, Strategist); every run with what each agent saw and said, and a
  right/wrong badge once the decision has been reviewed.
- **Trades**: every trade as a story (chart, the brief at entry, the AI calls, the exit).
- **Results**: accounts vs each other and vs holding BTC, equity, drawdown, R distribution, daily P&L.
- **AI**: is the AI earning its keep, call accuracy, cost by agent, decision reviews (right / wrong / R saved per
  decision-maker, with the reviewer's write-ups), what it's learning (news calibration, level reliability, close
  calls), health and the change log, shadow scoreboard, news, lessons and rules.
- **Help**: plain-English glossary and how the desk works.

Approving lessons and rules stays on the CLI; the dashboard is read-only. Frontend source:
`src/crypto_desk/dashboard/web` (React + TypeScript + Vite); the built app is committed in `dashboard/static/app`,
so running it needs no Node. After editing: `cd src/crypto_desk/dashboard/web && npm install && npm run build`.
Vendored: TradingView lightweight-charts 4.1.3 (Apache-2.0), Geist fonts (OFL).

## Intraday trading (the goal: day trades, long + short, leverage)

Holds of hours to a few days, long and short, leverage from risk-based sizing. Coins: BTC, ETH, SOL, BNB, DOGE.
Setups (pre-registered and backtested 2020-2026 on Hyperliquid costs, `docs/backtests/`):
**liquidation flush** (BTC only) and the **4h breakout** (all coins). Paper accounts, all starting at 2,000 USD:

| Account | What it is | Risk | Loss limits (day / week / kill switch) |
|---|---|---|---|
| `id_plain` | rules only: the control group | 1% | -3% / -8% / -15% |
| `id_ai` | same setups; the AI Chart Analyst and Risk Challenger can approve, veto or tighten | 1% | -3% / -8% / -15% |
| `id_aggr` | same AI verdicts as `id_ai` (reused, no extra AI calls), bigger size | 3%, up to 10x | -3% / -20% / -35% |
| `id_range` | experimental: bounces off code-detected support/resistance, AI decides; kept out of the comparison | 1% | -3% / -8% / -15% |

Entries are maker limit orders that expire after an hour. Exits: half at the first target (stop to break-even), the
rest trails; time exit. News scored 0-10 by the News Scout: 4+ blocks trades against the news, 6+ also closes them
and halves new size (same rule for every account, so the comparison stays fair).

```bash
uv run crypto-desk intraday run                # one run (full after a new 15m close, otherwise the live checks)
uv run crypto-desk intraday status
uv run crypto-desk intraday reset-halt --account id_ai
uv run crypto-desk ai lessons --intraday       # lessons (approve N / reject N with --intraday)
uv run crypto-desk filters list                # skip-rules: active and proposed (approve / reject / remove N)
uv run crypto-desk watcher                     # the real-time watcher (runs as a service on the server)
```

### Real time and live checks (9 Dec 2026)

- **Real-time watcher** (`crypto-desk-watcher` service, ~40 MB, no pandas/ccxt): streams Hyperliquid public trades
  and applies them to the paper accounts with the same simulator logic as the 15-minute replay. Limit fills, first
  targets, stops, trailing stops and time exits happen, and alert on Telegram, the moment price gets there.
- **Live risk**: account value is checked on every trade. The kill switch flattens and halts at once; the daily
  loss stop and weekly pause cancel resting entries at once; a position within 3% of liquidation is warned about
  once. Limit values come from the risk profiles and never change on their own.
- **Scan at the close**: the watcher starts the full run 5 s after each 15m candle closes (4h closes are 15m
  closes). Closed candles only. The `:01/:16/:31/:46` timer stays as a fallback.
- **Live checks every 2 minutes**: new headlines scored (only new, de-duplicated ones), 6+/10 news acts at once,
  and the Trade Manager reviews an AI position when price nears the stop or first target (0.25R), a 6+ headline
  hits its coin, funding spikes against it, or price moves 0.5R against it within the candle (at most once per
  position per 15 minutes, plus the hourly review). No scanning and no new entries between runs.
- **No double counting**: the run and the watcher share `data/desk.lock`; the run skips candles the watcher already
  covered; after a disconnect the watcher backfills from 1-minute candles, and if it's down the run catches up first.

### Learning loop (9 Dec 2026)

- **Decision reviews**: about a day after each setup, every take/skip call (AI veto or approval, challenger block,
  news block, filter, stand-aside guard, risk block, rules order) is marked right or wrong with the R it saved or
  cost, plus the price move after 4h and 24h. Clear AI mistakes (a veto that would have won 1R+, an approval that
  lost a full R) get a written review by the Reviewer (up to 3 a day): why it was wrong, which numbers misled it,
  and whether it's a repeatable error or bad luck.
- **Lessons on trial**: a lesson from a repeatable error goes live at once on the AI accounts (at most 2 trials at
  a time). It's kept if the analyst's next 10 reviewed calls are at least as accurate as before, otherwise it's
  removed automatically. Telegram note with a one-line undo either way.
- **Also scored**: news (did the 0-10 score match the move, was the direction right), levels (did support and
  resistance hold, by strength), close calls, Trade Manager exits and tightened stops.
- **Daily roll-up** (`data/learning.json`): accuracy by agent, setup, coin, session and volatility, read by the
  weekly strategist.
- **Skip-rules**: the strategist proposes rules, each backtested on 2020-2026. A rule that passes the gate
  (improves out-of-sample, doesn't hurt in-sample, keeps 30+ trades, skips at most half the setups) switches on by
  itself for all accounts, with a Telegram note and `crypto-desk filters remove N` to undo. Risk limits, leverage,
  position caps and the kill switch never change on their own.
- Every change is written to `data/changelog.jsonl` and shown on the AI page.

### Self-healing

- Data calls retry with backoff; a coin whose data fails is skipped and its candles replayed next run; if the AI
  fails or the monthly cap is hit, AI accounts follow the plain rules plan.
- Every run: expired orders and orders for a coin already held are cancelled; a duplicate position, a missing stop
  or a broken balance is alerted (never "fixed" by trading).
- Watchdog (every 30 min): restarts a missed job and its timer, restarts failed services, the dashboard if it stops
  answering, and the watcher if it goes quiet; prunes old charts and logs when the disk passes 85%; alerts low
  memory, a full disk or AI spend at 90% of the cap. Anything it can't fix goes to Telegram once.

### AI agents and cost

Live since 7 Dec 2026 (`ai.mode: live`), hard cap **$10/month** for all AI accounts together (alert at 80%; at
100% every AI call stops and the AI accounts follow the rules plan). Models: Sonnet for the Chart Analyst,
Challenger and Reviewers, Haiku for the News Scout and the Trade Manager's first look. Expected spend with the
live checks: about $3-5 a month. `uv run crypto-desk ai spend` shows it by agent.

## Daily trend following (paper benchmarks)

A **daily trend-following paper account** on live Hyperliquid public prices. It was the only approach that beat
holding BTC/ETH on a risk-adjusted basis in the 2020-2026 walk-forward backtest (see `docs/backtests/`). It now runs
alongside the intraday desk as a benchmark.

- BTC and ETH, half the money each, starting balance 200.
- **Long while the daily close is above its 200-day average, otherwise cash.**
- Size: each half x min(50% / 30-day volatility, 2x). Isolated margin at 3x, so liquidation sits far beyond the stop.
- Trailing stop: 3 x daily ATR(20) below the best close, only ever moves up. After a stop-out it waits for the
  signal to switch off and on again.
- Kill switch: 25% below peak equity closes everything and halts until you reset it.
- Costs: Hyperliquid taker fee 0.045% + 3bps slippage, hourly Hyperliquid funding.

```bash
uv run crypto-desk daily run        # one run: stop check, funding, and the daily rule once per new daily close
uv run crypto-desk daily status     # position, equity vs holding BTC, the levels that would trigger a buy/sell
uv run crypto-desk daily reset-halt # after a kill switch, when you're ready
```

### Three paper accounts

| Account | Rule | Notes |
|---|---|---|
| `main_sma200` | long above the 200-day average | the main strategy |
| `fast_sma50` | long above the 50-day average | faster comparison |
| `ai_sma200` | 200-day rule + AI agents | tests whether AI adds value |

### The AI account (`ai_sma200`)

Same rule, sizing, stops and kill switch as `main_sma200`. AI agents can only **reduce** risk:

- **Chart Analyst** (Sonnet 5.5): reads daily + 4h chart images and indicators (trend structure,
  support/resistance, RSI/MACD momentum, volume, divergences). On a buy signal: approve, veto, or approve with a
  tighter stop. Every day for open positions: hold, tighten the stop, or exit.
- **Risk Challenger** (Sonnet 5.5): argues against each buy; a serious objection blocks it.
- **News Scout** (Haiku 5.5): headlines only from major outlets, regulators and exchanges (plus CryptoPanic
  "important" if `CRYPTOPANIC_TOKEN` is set). Acts only on severe, confirmed news (official source or 2+ outlets):
  pause buys 24-48h, or exit on a severe event. No social posts.
- **Post-Trade Reviewer** (Sonnet 5.5): after every closed trade, explains the cause and proposes a lesson.

**Learning loop:** every AI decision is stored with its chart and reasoning (`data/ai_memory.db`, charts in
`data/charts/`) and scored 7 days later (was the veto/approval right?). Lessons you approve are fed into the
analyst's prompt; the analyst also sees its own track record. Nothing changes the rules without you.

```bash
uv run crypto-desk ai lessons        # proposed / approved lessons
uv run crypto-desk ai approve 3      # feed lesson #3 to the analyst from now on (or: ai reject 3)
uv run crypto-desk ai spend          # this month's AI spend by agent vs the cap
uv run crypto-desk ai accuracy       # how often each agent's calls were right
```

**Cost control:** `ai.mode: stub` (default) uses free deterministic stand-ins. To go live: put
`ANTHROPIC_API_KEY` in `.env`, set `ai.monthly_cap_usd` and `ai.mode: live`. At the cap every AI call stops and the
account follows the plain rule until next month (you get an alert). Sonnet calls enable Anthropic's server-side
refusal fallback (`fallbacks: "default"`); prompts are cached.

### Schedules on the Mac (superseded by the server)

Since 8 Dec 2026 everything runs on the server. Don't install the Mac schedules again, or the bot would run in two
places at once. The old commands, for reference:

```bash
uv run crypto-desk daily install-schedule     # creates ~/Library/LaunchAgents/com.cryptodesk.daily.plist
uv run crypto-desk daily uninstall-schedule   # removes it again
```

It runs every hour and at login (stop checks each run, the rule once after each 00:00 UTC daily close).
While the Mac is asleep nothing runs; the next run catches up on stops using the hourly candles it missed.
Log: `data/logs/daily.log`. State: `data/daily.db`.

### Alerts (Telegram and email)

You get an alert on every buy, sell and stop move, on the kill switch, and a weekly summary.

1. Telegram: message @BotFather in Telegram, send `/newbot`, follow the steps and copy the bot token.
   Send your new bot any message, then open `https://api.telegram.org/bot<TOKEN>/getUpdates` in a browser
   and copy the number after `"chat":{"id":`. That is your chat ID.
2. Email: use an SMTP account. For Gmail, turn on 2-step verification and create an App Password
   (Google Account > Security > App passwords); use smtp.gmail.com, port 587.
3. Put the values in `.env` (copy `.env.example`; `.env` is git-ignored and never leaves your Mac):
   `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USER`, `SMTP_PASSWORD`, `ALERT_EMAIL_TO`.
4. Switch the channels on in `config/config.yaml`: `alerts: {telegram: true, email: true}`.
5. Test: `uv run crypto-desk alerts-test`

## Status

| Area | State |
|---|---|
| Market data, scanner, simulator, risk layer, journal | done |
| Backtester (2020-2026, Binance history standing in for Hyperliquid) | done |
| Daily trend-following accounts | running (benchmarks) |
| Intraday accounts (rules, AI, AI 3%, Range) | running on the server |
| AI agents (analyst, challenger, news, manager, reviewers, strategist) | live, $10/month cap |
| Real-time watcher and live checks | running (9 Dec 2026) |
| Learning loop and self-healing | running (9 Dec 2026) |
| Telegram alerts | on |
| Dashboard | v3, live chart |

## Setup

You need Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
cd crypto-desk
uv sync
cp .env.example .env      # Telegram, ANTHROPIC_API_KEY (live AI); never commit .env
uv run pytest -q          # 164 tests
```

## Backtesting

`crypto-desk backtest` downloads free Binance futures history (2019 onwards) into `data/history/` (cached) and
replays it through the same scanner, rule planner, risk layer and simulator the live desk uses, with the
configured venue's fees, contract rules, $10 minimum and funding (Hyperliquid by default: 0.015% maker /
0.045% taker, funding hourly at 1/8 of the 8h rate). Hyperliquid's own API only serves recent candles,
so Binance prices stand in for Hyperliquid prices.

- Decisions at each 1h close; exits checked on 15m candles, worst case inside a candle.
- Limit entries fill only if price trades through the limit; market entries and stops pay taker + 3bps.
- Variants: playbook (trend_htf, vol_breakout, both) x exit (fixed 3R, 2-ATR trail, 3-ATR trail)
  x entry (market, limit) x risk profile.
- Each variant runs once continuously and once per calendar year from a fresh balance (bull, bear and
  crash years), plus a walk-forward check (each year, trade whatever did best in all earlier years).
- Benchmark: buy-and-hold BTC.

Output in `data/backtests/<time>/`: `summary.md`, `results_full.csv`, `results_by_year.csv`,
`walk_forward.csv`, `trades.csv`, `equity.png`. The AI agents are not in the loop.

## Original multi-playbook desk (legacy)

The first version of the desk (`crypto-desk once/run`, `data/desk.db`). Kept for reference; the intraday desk
above replaced it.


```bash
uv run crypto-desk scan          # print live indicators + setups, no trading
uv run crypto-desk once          # one full desk cycle, prints a summary
uv run crypto-desk run           # loop every 60s until Ctrl-C
uv run crypto-desk status        # accounts + open paper positions
uv run crypto-desk reset-halt standard   # clear a kill-switch halt (stop the loop first)
uv run crypto-desk backtest --start 2020-03-01   # free, no AI; first run downloads ~7 years of history
```

### Accounts (legacy desk)

Three paper accounts run side by side on the same setups: `standard`, `aggressive` (shadow) and `baseline`.
`baseline` skips the agents entirely (rule plan straight to the risk layer). If the agent accounts can't beat
it after API costs, the agents aren't earning their keep.

Everything is stored in `data/desk.db` (SQLite). Tables: `accounts`, `trades`, `decisions`,
`equity`, `events`, `agent_usage`. Delete the file to start again from the configured starting balance.

### How a cycle works (legacy desk)

1. **Feed** (`feed.py`): pulls candles (paged, because KuCoin returns 200 max per call), order
   book top, funding rate and open interest for each symbol.
2. **Housekeeping** (`simulator.py`): every closed 1m candle since the last cycle is replayed
   against open positions (stop, target, liquidation; if stop and target both trade in one candle
   the stop wins), then a live-price check, then funding at 00/08/16 UTC.
3. **Risk state** (`risk.py`): rolls the day and week anchors, tracks peak equity, trips the kill
   switch (flatten everything and halt) if equity falls too far from peak.
4. **Scanner** (`scanner.py`): closed candles only. Playbooks: trend_follow (15m entry), trend_htf
   (1h entry on the 4h trend), mean_reversion, news_reaction, squeeze_watch, vol_breakout, flush_fade.
   Cross-exchange funding/OI (Binance, Bybit, OKX public data) feeds a crowding filter: no chasing a side
   whose average funding is extreme. `stand_aside` (wide spread, chaotic ATR,
   stale data, news blackout) suppresses all other playbooks for that symbol.
5. **Agents** (`agents/`): analyst → challenger → pre-trade checker. Stubs for now.
   A setup that has been processed is not looked at again for 15 minutes.
6. **Risk evaluation**: per account. Agents only hand over a `TradePlan` (side, stop, target);
   sizing, leverage and every limit are decided here, in code.
7. **Executor** (`executor.py`): opens the position in the paper simulator and journals it.

### Risk profiles of the legacy desk (`config/config.yaml`)

| | standard | aggressive (shadow) |
|---|---|---|
| Risk per trade | 1% | 3% |
| Leverage | 2x (cap 5x) | 10x (cap 10x) |
| Stop | required, at most 50% of the way to liquidation (leverage steps down until it fits) | same |
| Max positions | 2 (one per symbol) | 2 |
| Daily loss stop | -3% | -8% |
| Weekly pause | -8% | -20% |
| Kill switch (from peak) | -15% | -35% |
| News blackout | ±15 min around events in `config/events.yaml` | same |
| Min reward:risk | 1.5 | 1.5 |

Size = equity × risk ÷ (stop distance + fees + stop slippage), rounded down to whole contracts
(BTC 0.001, ETH 0.01) and shrunk if the margin does not fit. Note that with 200 USDT and 1% risk,
a BTC stop wider than about 2,000 USDT cannot be sized, because one contract would already risk
more than 2 USDT. The risk layer rejects those trades rather than rounding up.

Add scheduled events (CPI, FOMC, etc.) to `config/events.yaml` to get the news blackout.

## Server

Any small Linux server works (1 vCPU / 1 GB is enough). Run each part as a systemd service or timer:

| Unit | What |
|---|---|
| watcher (service) | `crypto-desk watcher`: real-time fills, stops and risk; starts the intraday run at each 15m close and the live checks every 2 min |
| intraday (timer, fallback) | `crypto-desk intraday run` at :01/:16/:31/:46 |
| daily (timer) | `crypto-desk daily run`, hourly |
| watchdog (timer) | `crypto-desk watchdog`, every 30 min (missed-run alerts and self-healing) |
| strategist (timer) | `crypto-desk strategist run`, weekly |
| dashboard (service) | `crypto-desk dashboard --no-open`, bound to 127.0.0.1; open it through an SSH tunnel |

Keys go only in `.env` on the server (git-ignored). Never expose the dashboard port to the internet.
