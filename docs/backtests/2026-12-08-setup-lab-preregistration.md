# Setup lab: pre-registration (written and committed before any result was seen)

Date: 8 Dec 2026. Coins: BTC, ETH, SOL perpetuals. Goal: intraday / short-swing setups (hold hours to 1–3 days),
long and short, leverage, that show evidence beyond luck after realistic costs. Research only: nothing here
changes the live accounts.

## Data (free, already cached)
- Binance USD-M futures OHLCV: 15m, 1h, 4h, 1d. BTC from 2019-09, ETH 2019-11, SOL 2020-09.
- Binance 8h funding rates, same span.
- NOT available historically, so setups that need them are dropped rather than faked:
  open interest (Binance serves ~30 days), taker buy/sell volume / CVD, liquidations, order book.

## Costs and execution (Hyperliquid, same as the live simulator)
- Fees from the configured venue (maker on limit entries and the first target, taker on market entries,
  stops and time exits). Slippage 3 bps + 0.5 bp half-spread on every taker fill.
- Funding: Binance 8h rate, charged hourly at 1/8 on the open notional (longs pay positive funding).
- Signal at a bar close; entry evaluated on the following 15m bars.
  - market: next 15m open.
  - limit: signal close -/+ 0.1 x 15m ATR, must trade THROUGH the price within 1h, else cancelled.
- Worst case inside a bar: the stop is checked before any target; a bar that fills a limit can also stop it.
- Sizing: 1% of equity at risk, notional capped at 5x equity (if the stop is tight the cap shrinks the risk).
  Results are in R = P/L as a multiple of 1% of equity, after all costs.
- Exits (the live intraday exits): 50% off at 1.5R, stop to breakeven, rest trails at 2 x 1h ATR from the
  best price, time exit after the setup's max hold (24h unless stated).
- One position per setup per coin at a time; new signals while in a trade are ignored.

## Trend filter ("htf"), tested ON and OFF for every setup
Long only if 4h EMA20 > EMA50 and the daily close > its 200-day SMA; short only in the mirror case
(latest CLOSED 4h and daily bars). This is the filter the live setups use.

## Candidate setups (13), each with ONE parameter at two values
| # | setup | rule | parameter | stop | hold |
|---|---|---|---|---|---|
| 1 | flush_fade (live id_flush) | 15m bar range > K x ATR, volume > 3x avg; red & close in top 60% -> long, green & close in bottom 60% -> short | K = 3, 4 | beyond the bar's extreme + 0.5 ATR15 | 24h |
| 2 | failed_break (live id_failed_break) | 1h low < lowest low of prior N bars, closes back above it, close in top 40% of bar, vol > 1.2x -> long; mirror | N = 20, 48 | bar extreme + 0.25 ATR1h | 24h |
| 3 | prior-day sweep | 1h trades below the prior UTC day's low and closes back above it, close position > C -> long; mirror at the prior-day high; first sweep per side per day | C = 0.5, 0.7 | bar extreme + 0.25 ATR1h | 24h |
| 4 | 4h Donchian momentum | 4h close > highest high of prior N 4h bars -> long; mirror | N = 20, 55 | 2 x ATR4h | 72h |
| 5 | 1h EMA pullback | 4h EMA20 > EMA50 and close > EMA20; a 1h low in the last 3 bars touched EMA20, close > EMA20 and > previous close, RSI in [40, R] -> long; mirror (RSI in [100-R, 60]) | R = 60, 70 | lowest low of 3 bars - 0.25 ATR1h | 24h |
| 6 | 1h volatility squeeze | Bollinger(20,2) inside Keltner(20, 1.5 ATR) for >= N bars ending last bar; close above upper BB -> long, below lower -> short | N = 6, 12 | 20-bar mid line (at least 0.5 ATR1h) | 24h |
| 7 | opening-range breakout | session open S; range = its first 60 min; first 15m close beyond the range within the next 4h with volume > 1.2x -> trade the break; once per session | S = London 07:00, NY 13:30 UTC | range midpoint | 24h |
| 8 | VWAP stretch fade | 1h close more than K x ATR1h from the UTC-day VWAP with RSI < 30 (long) / > 70 (short) | K = 2, 3 | bar extreme + 0.5 ATR1h | 12h |
| 9 | funding extreme fade | latest funding >= P-th percentile of the past 90 days (and > 0); 1h bar makes a 24h high and closes red in its bottom 40% -> short; mirror for negative funding at a 24h low | P = 95, 99 | bar extreme + 0.25 ATR1h | 24h |
| 10 | BTC leads alts (ETH, SOL only) | BTC 1h move > K x its 1h ATR% and the alt moved < half as much the same way -> trade the alt in BTC's direction | K = 1.5, 2.5 | 1.5 x ATR1h | 24h |
| 11 | Monday weekend-range break | Monday UTC: first 1h close beyond the Sat-Sun range; optional volume > 1.2x | volume filter = off, on | range midpoint, capped at 3 ATR1h | 24h |
| 12 | 1h RSI divergence | new 20-bar low, lower than the swing low 5-20 bars ago, RSI > that swing's RSI + 3, RSI < L, green bar -> long; mirror | L = 35, 45 (short: > 65, 55) | bar extreme + 0.25 ATR1h | 24h |
| 13 | cascade continuation | 15m bar range > K x ATR, volume > 3x, closes in its top 20% green -> long; bottom 20% red -> short | K = 3, 4 | candle midpoint | 24h |

Grid per setup and coin: 2 parameter values x filter on/off x limit/market = 8 variants.
Total: 13 x 8 x 3 coins - 8 (BTC-leads on BTC) = **304 variants**.

Evidence notes (brief search, abstracts only): intraday time-series momentum in BTC (Shen, Urquhart & Wang,
Financial Review 2022); negative autocorrelation (reversal) at 1-4h (De Nicola, Ledger); BTC->ETH lead-lag
measurable but "barely exploitable" (Sifat et al. 2019); calendar/weekend effects "not persistent"
(Baur et al. 2019); funding extremes as a reversal signal are practitioner lore with weak quantitative support.

## Selection and judgement (fixed now)
- In-sample (tuning): 2020-07-01 to 2023-12-31 (SOL from when 200 daily bars exist, ~2021-04).
- Out-of-sample (judging, untouched during selection): 2024-01-01 to 2026-12-07.
- For each setup x coin, pick the ONE variant with the best in-sample average R among variants with >= 30
  in-sample trades. Its out-of-sample result is the verdict.
- PASS needs all of: in-sample avg R > 0 and PF > 1.05; out-of-sample >= 30 trades, PF >= 1.15,
  avg R >= +0.05, t-stat of R >= 2.0, positive in at least 2 of 2024 / 2025 / 2026.
- Luck: up to 38 setup x coin picks. With a one-sided p of ~0.023 at t = 2, about 1 pass is expected
  by chance alone even if nothing works. Results are reported with that in mind.
- Walk-forward for any pass: each year, the variant with the best record in all prior years.
- Portfolio: the passes (or, if none, the best 2-3 by out-of-sample R, clearly labelled) combined across
  coins, max 2 open positions, at 1% risk / 5x and 3% risk / 10x, daily -3% stop on new entries,
  kill switch at -15% / -35% from peak.
- Nothing is added to the live accounts from this study without the owner's go-ahead.
