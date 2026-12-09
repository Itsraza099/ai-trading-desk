# Range bounce setup — pre-registration (9 Dec 2026, written before any result)

the owner (9 Dec, 09:10): "BTC bounced between 48k and 46k all day yesterday and that should have been traded,
both ways ... BTC is best traded when it's going sideways ... be careful it doesn't break below/above your level."

Question: when the market is clearly ranging, does buying the floor and selling the ceiling make money after
Hyperliquid fees, slippage and funding? Trend-agnostic (no 4h/daily trend filter), but only active in a range.

## Related setups that already failed (and what is different here)
- **15m VWAP fade** (setup lab, 8 Dec): faded stretches from VWAP in any market, including trends. Here a
  trade needs a *confirmed range* first (several touches of both edges, weak trend strength).
- **Failed breakout** (1h sweep of the 20-bar high/low that closes back inside, with the trend): lost on every
  coin. Its stop sat at the sweep wick and its target was 1.5R / trail, i.e. it expected a trend leg.
  Here the targets are *inside the range* (middle, then the far edge) and the trade is closed as soon as the
  range breaks.
- **Prior-day high/low sweep** ideas: same difference — no range validation, trend-style exits.

## Range (decided on closed 1h bars only, re-evaluated at every 15m close; no look-ahead)
Window: the last **L** closed 1h bars.
- Top = highest high, Bottom = lowest low of the window; width W = Top − Bottom; ATR = 1h ATR(14).
- Width: **3 ≤ W / ATR ≤ 10** (too tight = noise, too wide = not a range).
- Touches: at least **2 separate touches of each edge**: 1h bars whose high is within 0.25·ATR of Top
  (low within 0.25·ATR of Bottom); touches count as separate only if ≥ 3 bars apart.
- Trend strength: 1h **ADX(14) < A**.
- The range must not have broken: the last closed 15m bar's close is inside [Bottom, Top].

## Entry (both directions, one position per coin)
- **Zone**: long zone = Bottom … Bottom + 0.25·ATR; short zone = Top − 0.25·ATR … Top.
- Variant E1 **edge limit**: a resting maker limit at the inner edge of the zone (Bottom + 0.25·ATR for longs,
  Top − 0.25·ATR for shorts), live while the range is valid; filled when a 15m bar trades through it.
- Variant E2 **rejection**: a 15m bar trades into the zone and closes back inside the range with a rejection
  (long: close in the top 40% of the bar; short: close in the bottom 40%); then a maker limit at that close
  − 0.1·15m ATR (longs; + for shorts), valid 4 bars (the setup lab's limit rule).

## Exit (range frozen at entry)
- Stop: **0.5·ATR beyond the edge** (Bottom − 0.5·ATR for longs, Top + 0.5·ATR for shorts). Taker + slippage.
- Range break: a 15m **close beyond the edge** (below Bottom for longs, above Top for shorts) → exit at the
  next bar's open (taker + slippage), if the stop hasn't already hit.
- Targets: **50% at the middle** of the range (maker), then the stop moves to breakeven; the rest at the far
  edge minus 0.25·ATR (maker).
- Time exit: **24 h** after the fill (taker).
- Funding charged on the open size, Binance USD-M history (as in the setup lab).

## Costs, data, samples
- Hyperliquid maker 0.015%, taker 0.045% (config). Slippage on taker fills: 3 + 0.5 bps BTC/ETH/SOL,
  5 + 2 bps BNB/DOGE (as in the expansion test).
- Binance USD-M futures 15m/1h bars, BTC, ETH, SOL, BNB, DOGE.
- In-sample 2020-07-01 … 2023-12-31 (choose the variant). Out-of-sample 2024-01-01 … 2026-12-07 (judge it).
- Results in R (1% risk per trade, leverage capped at 5x), as before.

## Grid (8 variants, all reported)
L ∈ {24, 48} hours × A ∈ {20, 25} × entry ∈ {E1, E2}.
Selection: the variant with the best pooled in-sample average R among those with ≥ 150 in-sample trades.

## Verdict rules (fixed now)
- **Pass**: out-of-sample average R > 0, profit factor ≥ 1.10, ≥ 150 trades, positive on ≥ 3 of 5 coins,
  and in-sample average R > 0. → propose adding it to all intraday accounts (after the owner approves).
- **Marginal**: out-of-sample average R > 0 but one of the other tests fails. → propose a separate
  experimental paper account "Range (AI)" so live evidence builds without touching the main comparison.
- **Fail**: out-of-sample average R ≤ 0. → say so; not added.

## Sanity check (not tuning)
7–8 Dec 2026 on BTC with Hyperliquid candles: list what the selected variant would have done. Reported for
illustration only; it cannot change the verdict.
