# Breakdown / breakout continuation (pre-registered 9 Dec 2026)

Rules: `docs/backtests/2026-12-09-breakdown-continuation-preregistration.md`. 32 variants on BTC, ETH, SOL, BNB,
DOGE; Hyperliquid fees, slippage, funding; one position per coin. Price-only (no dated news history).

Selected on in-sample average R: **R1.5 V2.5 6h pullback trend**. Out-of-sample: 436 trades (2.85/week),
average -0.067R, profit factor 0.87, t = -1.25, positive on 2 of 5 coins.
In-sample: 365 trades, average 0.026R.

**FAIL** (needs OOS avg R > 0, PF >= 1.10, >= 150 trades, >= 3 of 5 coins positive, IS > 0).

## Per coin (selected variant)
| coin | IS_trades | IS_avg_R | IS_pf | IS_t | OOS_trades | OOS_avg_R | OOS_pf | OOS_t |
|---|---|---|---|---|---|---|---|---|
| BTC | 88 | -0.015 | 0.96 | -0.14 | 103 | -0.149 | 0.73 | -1.32 |
| ETH | 79 | 0.062 | 1.15 | 0.51 | 95 | -0.095 | 0.8 | -0.88 |
| SOL | 65 | 0.11 | 1.26 | 0.82 | 77 | 0.031 | 1.07 | 0.27 |
| BNB | 68 | -0.072 | 0.85 | -0.55 | 88 | -0.136 | 0.76 | -1.08 |
| DOGE | 65 | 0.058 | 1.15 | 0.47 | 73 | 0.063 | 1.14 | 0.43 |

## Shock bucket (range >= 3 ATR and volume >= 3x, pullback, 24h, no filter): news proxy, information only
In-sample: {'trades': 353, 'avg_R': -0.013, 'pf': 0.97, 't': -0.26}. Out-of-sample: {'trades': 338, 'avg_R': -0.056, 'pf': 0.88, 't': -0.95}.

## How many variants were positive out-of-sample
4 of 32. All variants: `grid.csv`.
