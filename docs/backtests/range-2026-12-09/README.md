# Range bounce (pre-registered 9 Dec 2026)

Rules: `docs/backtests/2026-12-09-range-bounce-preregistration.md`. 8 variants on BTC, ETH, SOL, BNB, DOGE;
Hyperliquid fees, slippage, Binance funding; one position per coin; results in R (1% risk, 5x cap).

Selected on in-sample average R: **L48 ADX<25 reject**. Out-of-sample 2024-01 … 2026-12-07: 218 trades (1.4/week), average -0.225R, profit factor 0.67, t = -2.33, win rate 26%, positive on 0 of 5 coins. In-sample: 171 trades, average -0.157R.

**FAIL** (pass needs OOS avg R > 0, PF ≥ 1.10, ≥ 150 trades, ≥ 3 of 5 coins positive, IS > 0; marginal = OOS avg R > 0 only).

## Per coin (selected variant)
| coin | IS_trades | IS_avg_R | IS_pf | IS_t | IS_win | OOS_trades | OOS_avg_R | OOS_pf | OOS_t | OOS_win |
|---|---|---|---|---|---|---|---|---|---|---|
| BTC | 24 | 0.301 | 1.51 | 0.77 | 0.375 | 40 | -0.082 | 0.87 | -0.34 | 0.325 |
| ETH | 37 | 0.128 | 1.24 | 0.55 | 0.378 | 35 | -0.174 | 0.75 | -0.69 | 0.257 |
| SOL | 39 | -0.329 | 0.53 | -1.61 | 0.205 | 44 | -0.234 | 0.64 | -1.07 | 0.205 |
| BNB | 39 | -0.206 | 0.72 | -0.86 | 0.282 | 50 | -0.313 | 0.56 | -1.6 | 0.24 |
| DOGE | 32 | -0.564 | 0.35 | -2.67 | 0.156 | 49 | -0.279 | 0.6 | -1.46 | 0.265 |

## Out-of-sample by year
| y | count | mean | sum |
|---|---|---|---|
| 2024 | 76 | -0.176 | -13.4 |
| 2025 | 76 | -0.184 | -14.016 |
| 2026 | 66 | -0.326 | -21.537 |

## Out-of-sample by exit reason
| why | count | mean |
|---|---|---|
| breakeven | 25 | 0.446 |
| range broke | 84 | -0.714 |
| stop | 75 | -1.16 |
| target | 19 | 2.945 |
| time | 15 | 2.065 |

## All 8 variants
| variant | IS_trades | IS_avg_R | IS_pf | IS_t | IS_win | OOS_trades | OOS_avg_R | OOS_pf | OOS_t | OOS_win |
|---|---|---|---|---|---|---|---|---|---|---|
| L24 ADX<20 edge | 286 | -0.394 | 0.48 | -5.54 | 0.21 | 332 | -0.303 | 0.6 | -4.02 | 0.226 |
| L24 ADX<20 reject | 149 | -0.189 | 0.67 | -2.09 | 0.356 | 214 | -0.201 | 0.67 | -2.52 | 0.332 |
| L24 ADX<25 edge | 457 | -0.384 | 0.5 | -6.53 | 0.197 | 511 | -0.236 | 0.68 | -3.71 | 0.235 |
| L24 ADX<25 reject | 249 | -0.207 | 0.65 | -2.94 | 0.333 | 318 | -0.19 | 0.69 | -2.83 | 0.314 |
| L48 ADX<20 edge | 219 | -0.515 | 0.41 | -5.61 | 0.142 | 246 | -0.384 | 0.52 | -4.3 | 0.175 |
| L48 ADX<20 reject | 97 | -0.143 | 0.79 | -0.9 | 0.278 | 141 | -0.224 | 0.65 | -2.12 | 0.284 |
| L48 ADX<25 edge | 380 | -0.462 | 0.46 | -6.27 | 0.139 | 379 | -0.328 | 0.59 | -4.07 | 0.174 |
| L48 ADX<25 reject | 171 | -0.157 | 0.77 | -1.41 | 0.275 | 218 | -0.225 | 0.67 | -2.33 | 0.257 |

Positive out-of-sample: 0 of 8 variants.

## Sanity check: 7–8 Dec 2026, BTC (Hyperliquid candles; illustration only)
No variant traded. Under the pre-registered rules no valid range existed from 7 Dec to 9 Dec 09:00. ADX was low (13–15) and the width was fine (3–7 × 1h ATR). But the floor was touched only once: the 46,184 low on 8 Dec. The top near 48,150 was touched 2–3 times in the 24-hour window. The rules need two separate touches of each edge.
In hindsight the day looks like a clean 46k–48k range. On the 1h chart it was one test of each side, not a repeated pattern.
