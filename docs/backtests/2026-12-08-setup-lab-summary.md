# Setup lab, 8 Dec 2026: plain-English summary

Full tables: `setup-lab-2026-12-08/README.md`. Rules fixed beforehand: `2026-12-08-setup-lab-preregistration.md`.
Rerun (free, ~10 s): `uv run python -m crypto_desk.setup_lab`.

**Verdict: none of the 13 setups passed on any coin.** 304 variants, tuned on 2020–2023, judged on 2024–2026,
after Hyperliquid fees, slippage and funding. Only 24% of all variants made money out-of-sample.

What stood out:
- **4h Donchian momentum** (buy a 4h close above the last 55 bars' high, short the mirror, with the trend
  filter, 72h max hold) was the only setup that made money on **all three coins in both periods**. Small and
  steady: about +0.04R a trade, profit factor 1.2, ~3 trades a week across BTC/ETH/SOL, max drawdown -7%.
  Not statistically strong (t 1.5 out-of-sample), and it was singled out after seeing results, so it is a
  candidate to keep testing, not a proven edge. It agrees with the published evidence on intraday momentum
  and with this project's earlier finding that 1h–4h trend following was the only positive result.
- **1h volatility squeeze** (SOL), **BTC-leads-ETH** and the **Monday weekend-range break** (BTC) looked best
  out-of-sample, but on few trades and with no statistical strength.
- The two **setups the bot trades now** are among the weaker ones. Failed breakout lost money on every coin
  in both periods. Flush fade made money on BTC in 2024–2026 (+0.27R, PF 1.6) but lost in 2020–2023 and on ETH.
- Clear losers everywhere: VWAP stretch fade, opening-range breakout on BTC/ETH, 1h EMA pullback, cascade
  following, prior-day high/low sweeps, funding-extreme fades, RSI divergence.
- Fees and funding eat roughly 7–25% of the gross winnings; setups that trade often lose most to costs.

Not tested (no history available for free): open interest, taker buy/sell flow (CVD), liquidation data.
The bot could start recording them live so they can be tested in a few months.
