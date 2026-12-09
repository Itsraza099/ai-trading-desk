# Breakdown / breakout continuation (pre-registered 9 Dec 2026, before any result)

Why: the owner (8 Dec) wants big news-driven slides like 7 Dec (BTC -5.5% in 5h) and the 3-5 Dec quantum crash shorted.
The current setups were on the right side of only 7% of 3%-in-6h moves in 2024-26. The earlier "cascade_follow"
(enter right after one big 15m candle, stop at its midpoint) lost on every coin, so this design differs: an
hourly break of the day's range, then wait for a pullback, stop behind the breakdown candle.

## Rule (short; the long is the mirror)
- Signal: a 1h candle closes below the lowest low of the previous 24 1h candles, its range is >= R x 1h ATR,
  volume >= V x its 20-bar average, and it closes in the bottom 30% of its range.
- Entry, two variants: **pullback** = limit sell at the breakdown candle's close + 50% of (high - close), valid
  6 hours; **market** = next 15m open.
- Stop: breakdown candle high + 0.25 x 1h ATR. Exits as every other setup: half at 1.5R and stop to breakeven,
  the rest trails 2 x 1h ATR, time exit after H hours.
- Trend filter variant: shorts only when 4h EMA20 < EMA50 and daily close < 200-day SMA (longs the mirror).
- Grid (32 variants): R in {1.5, 2.5}, V in {1.5, 2.5}, H in {6, 24}, entry {pullback, market}, filter {on, off}.
- "Shock" bucket (news proxy, reported, not selected on): R >= 3 and V >= 3, pullback entry, 24h, no filter.

## Data and costs
BTC, ETH, SOL, BNB, DOGE; Binance USD-M 15m/1h/4h/1d history and funding (no dated news history exists before
9 Dec, so this is a price-only proxy). Hyperliquid fees (maker 0.015% / taker 0.045%), slippage 3+0.5 bps on
BTC/ETH/SOL, 5+2 bps on BNB/DOGE. One position per coin at a time. In-sample 2020-07 .. 2023-12, out-of-sample
2024-01 .. 2026-12-07.

## Selection and pass (decided now)
- Pick ONE variant: the best pooled in-sample average R (5 coins), with >= 150 in-sample trades.
- Pass only if, out-of-sample on that variant: pooled average R > 0, profit factor >= 1.10, >= 150 trades,
  positive on at least 3 of the 5 coins, and the in-sample average R > 0 too.
- If it passes: report trades/week, returns at 1% and 3% risk alone and together with the 4h breakout, and the
  correlation with it. It goes to the paper accounts only after the owner approves; news-triggered sizing stays off
  until the news archive has enough history to test it.
