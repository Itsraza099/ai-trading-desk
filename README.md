# crypto-desk

[![tests](https://github.com/Itsraza099/ai-trading-desk/actions/workflows/tests.yml/badge.svg)](https://github.com/Itsraza099/ai-trading-desk/actions/workflows/tests.yml)

**An AI-assisted crypto day-trading desk, run as a controlled experiment on paper money.**

Rule-based setups on Hyperliquid perpetual futures are traded side by side by a plain rules account (the control
group) and accounts whose trades are reviewed by a team of LLM agents. A hard-coded risk layer sizes every trade, a
simulator fills it, a real-time watcher handles fills and stops as they happen, and a learning loop scores every
decision the desk makes. It is built to run 24/7 on a small (1 GB) Linux server, with a live trading dashboard.

> **Paper trading only.** There are no exchange keys anywhere in the code; the market-data client is unauthenticated
> and the simulator is the only "exchange". This is an engineering project, not financial advice.
> (UK: the FCA bans the sale of crypto derivatives to retail consumers.)

### ▶ [Open the live demo](https://itsraza099.github.io/ai-trading-desk/) (runs in the browser, nothing to install)

[![Terminal](docs/screenshots/terminal.png)](https://itsraza099.github.io/ai-trading-desk/)

<sub>The demo and screenshots use the built-in fake data (`--demo`), not real results. The live demo is a static
snapshot rebuilt on every push (`scripts/build_static_demo.py`, `.github/workflows/demo.yml`).</sub>

## Run the demo locally (2 commands, no keys, no cost)

```bash
uv sync
uv run crypto-desk dashboard --demo      # http://127.0.0.1:8791, seeded fake data, labelled DEMO
```

```bash
uv run pytest -q                          # 164 tests, no network needed
```

Needs Python 3.12+ and [uv](https://docs.astral.sh/uv/). The frontend is prebuilt, so no Node is needed to run it.

## What it does

```
 Hyperliquid public data ──► Scanner (closed 15m/4h candles) ──► Market Brief ──► Chart Analyst (LLM, chart images)
        │                                                                              │
        │ trades (websocket)                                                     Risk Challenger (LLM)
        ▼                                                                              │
 Real-time watcher ◄──── paper accounts ◄──── Executor ◄──── Risk Layer (code: size, leverage, loss limits)
  fills, stops, targets,        │
  kill switch, loss stops       ├──► Trade Manager (LLM): hourly + on events, can only reduce risk
                                ├──► Decision reviewer: was each take/skip call right, 24h later?
                                └──► Weekly Strategist: proposes skip-rules, each backtested 2020-2026
```

- **A real experiment, not a demo strategy.** Four paper accounts trade the same setups: rules only (control), AI
  reviewed, AI reviewed at 3x the risk, and an experimental range-trading account. The question it answers: does LLM
  chart reading add an edge after costs?
- **Honest backtesting.** Setups were pre-registered before testing (`docs/backtests/*preregistration.md`), tuned on
  2020-2023 and judged out-of-sample on 2024-2026, with exchange fees, slippage and funding. The result is reported
  as it came out: of 13 intraday setups (304 variants), none passed on every test; only a 4h momentum breakout held
  up on all three coins, and it trades live as a candidate, not a proven edge
  ([summary](docs/backtests/2026-12-08-setup-lab-summary.md)). The daily trend-following benchmark
  (long above the 200-day average) had a -17% worst drawdown against -77% for buy-and-hold
  ([report](docs/backtests/2026-12-05-daily-trend.md)).
- **LLM agents with guard rails.** The agents can approve, veto or tighten a stop, never add size or widen a stop.
  Sizing, leverage and every loss limit live in code. A monthly spend cap ($10) cuts all AI calls at the limit and the
  accounts fall back to the rules. Prompt caching, structured JSON outputs, deterministic stubs for tests.
- **Real time on a 1 GB server.** A ~40 MB asyncio websocket watcher applies every trade to the paper accounts with
  the same simulator logic as the 15-minute replay, so fills, first targets, stops, trailing stops and the kill
  switch act the moment price gets there. A file lock and a "covered up to" marker guarantee nothing is processed
  twice; gaps after a disconnect are backfilled from 1-minute candles.
- **Learning loop.** Every take/skip decision is scored against what its trade would have done. Clear AI mistakes get
  a written review; lessons from repeatable errors go live on trial and are removed automatically if accuracy drops.
  Skip-rules that pass a backtest gate switch on by themselves, with a change log and one-line undo. Risk limits never
  change on their own.
- **Self-healing.** Retries with backoff, data and AI fallbacks, a watchdog that restarts missed jobs and failed
  services, order/position consistency checks, disk and memory checks, and a Telegram alert for whatever it can't fix.
- **Trading dashboard.** React + TypeScript + Vite with TradingView lightweight-charts: live streaming candles,
  levels, orders and positions with live P&L, the agent team as a flow with what each agent saw and said, trade
  replays, results, and the AI's accuracy and cost. Works on a phone.

## Screenshots

| | |
|---|---|
| ![Agents](docs/screenshots/desk.png) **Agents**: each setup's path through the team, with right/wrong badges once reviewed | ![AI](docs/screenshots/ai.png) **AI**: decision reviews, what it's learning, health and change log, cost per agent |
| ![Trades](docs/screenshots/trades.png) **Trades**: every trade as a story, with the brief and the AI calls | ![Results](docs/screenshots/results.png) **Results**: accounts vs each other and vs holding BTC |

<p><img src="docs/screenshots/phone-terminal.png" width="260"> <img src="docs/screenshots/phone-ai.png" width="260"></p>

## Tech

| | |
|---|---|
| Language | Python 3.12 (uv), TypeScript |
| Data | Hyperliquid public REST + websocket (ccxt, websockets), Binance history for backtests |
| Analysis | pandas, NumPy, matplotlib (chart images for the AI) |
| AI | Anthropic Claude API (Sonnet for analysis, Haiku for news and first-look management) |
| Storage | SQLite (journal, AI memory, usage), JSON state |
| Web | Starlette API, React + Vite + lightweight-charts |
| Ops | designed for systemd services and timers on Linux, file locks, Telegram alerts (optional) |
| Tests | pytest, 164 tests: simulator, risk, scanner, desk cycles, watcher, learning loop, self-healing, dashboard API |

About 11k lines of Python, 2.5k of tests and 3k of TypeScript.

## Repository map

```
src/crypto_desk/
  feed.py, scanner.py, indicators.py   market data and setups (closed candles only)
  risk.py, simulator.py, journal.py    the risk layer, the paper exchange, the trade journal
  intraday_desk.py                     the 15-minute run and the 2-minute live checks
  watcher.py                           real-time fills, stops, targets and risk (websocket)
  ai/                                  agents, prompts, news scoring, memory, spend cap
  decision_review.py, learning.py      scoring every decision; daily roll-up
  strategist.py, filters.py            weekly rule proposals, backtest gate, auto-apply + undo
  health.py, watchdog.py, changelog.py self-healing and the change log
  backtest*.py, setup_lab.py           backtesters and the pre-registered setup lab
  dashboard/                           API, demo data, React app (web/) and its build (static/app)
docs/backtests/                        pre-registrations and results
docs/OPERATIONS.md                     the full operating manual
```

## Running it for real (still paper)

See [docs/OPERATIONS.md](docs/OPERATIONS.md). AI is off by default
(`ai.mode: stub`, free deterministic stand-ins). To use real Claude calls, put `ANTHROPIC_API_KEY` in `.env` (never
committed), set `ai.mode: live` and keep `ai.monthly_cap_usd` low.

## About the author

Built by **Raza Naazer** · [LinkedIn](https://www.linkedin.com/in/raza-naazer-82aba0171/)

Designed, built and run end to end: data pipelines, backtesting research, LLM agent design and cost control, a
real-time service on a small server, and the trading dashboard.
