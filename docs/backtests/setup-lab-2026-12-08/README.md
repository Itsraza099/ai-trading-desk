# Setup lab results (pre-registered 8 Dec 2026)

Rules: see `2026-12-08-setup-lab-preregistration.md` (committed before these results).
In-sample (tuning) 2020-07-01 to 2024-01-01; out-of-sample (verdict) 2024-01-01 to 2026-12-07.
Binance prices, Hyperliquid fees, 3 bps slippage, funding charged. R = result as a multiple of the 1% risked.
Variants tested: **304**. Setup x coin picks judged: **38**; about 1 pass is expected by luck alone.

## Verdict per setup x coin (best in-sample variant, judged out-of-sample)
| coin | setup | variant | IS_trades | IS_avg_R | IS_pf | OOS_trades | OOS_per_week | OOS_win_rate | OOS_avg_R | OOS_pf | OOS_t_stat | OOS_return_pct | OOS_max_dd_pct | OOS_fees_pct_of_gross_wins | OOS_R_2024 | OOS_R_2025 | OOS_R_2026 | PASS |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| ETH | btc_leads | K=1.5 no-filter limit | 87 | -0.02 | 0.96 | 64 | 0.42 | 40.6 | 0.203 | 1.49 | 1.3 | 13.3 | -11.3 | 7.5 | 9.3 | -2 | 5.7 | False |
| SOL | squeeze_1h | N=6 trend-filter market | 72 | 0.151 | 1.37 | 68 | 0.44 | 44.1 | 0.156 | 1.36 | 1.05 | 10.6 | -7 | 10.6 | -4.7 | 4.7 | 10.5 | False |
| BTC | weekend_break | vol=True trend-filter limit | 50 | 0.052 | 1.21 | 40 | 0.26 | 47.5 | 0.113 | 1.38 | 0.86 | 4.5 | -3.5 | 8.7 | 3.4 | 1 | 0 | False |
| SOL | opening_range | S=ny trend-filter limit | 212 | 0.172 | 1.32 | 223 | 1.46 | 39.5 | 0.061 | 1.1 | 0.58 | 11.6 | -23.2 | 8.5 | -16.3 | 17.9 | 12.1 | False |
| BTC | donchian_4h | N=55 trend-filter limit | 160 | 0.055 | 1.26 | 147 | 0.96 | 38.1 | 0.047 | 1.23 | 0.95 | 6.8 | -6.3 | 9.4 | 1.3 | -0.4 | 6 | False |
| ETH | donchian_4h | N=55 trend-filter limit | 175 | 0.016 | 1.09 | 127 | 0.83 | 39.4 | 0.047 | 1.23 | 0.91 | 5.9 | -3.9 | 6.5 | 1.9 | 3 | 1.1 | False |
| ETH | squeeze_1h | N=12 trend-filter limit | 64 | 0.121 | 1.29 | 40 | 0.26 | 42.5 | 0.038 | 1.09 | 0.22 | 1.3 | -5.2 | 11.0 | 4 | -1.5 | -0.9 | False |
| ETH | weekend_break | vol=False no-filter limit | 111 | 0.052 | 1.22 | 110 | 0.72 | 32.7 | 0.033 | 1.11 | 0.41 | 3.3 | -7 | 8.4 | 4.2 | 6 | -6.6 | False |
| SOL | donchian_4h | N=20 trend-filter limit | 177 | 0.072 | 1.39 | 181 | 1.18 | 42.0 | 0.029 | 1.16 | 0.73 | 5.1 | -7 | 6.7 | 2.4 | 1.1 | 1.6 | False |
| BTC | failed_break | N=48 trend-filter limit | 161 | -0.029 | 0.94 | 150 | 0.98 | 42.7 | 0.02 | 1.04 | 0.22 | 2.1 | -12.8 | 12.6 | -0.8 | -6.7 | 10.5 | False |
| ETH | funding_fade | P=99 no-filter limit | 71 | -0.024 | 0.96 | 61 | 0.4 | 42.6 | 0.01 | 1.02 | 0.06 | 0.2 | -9.4 | 8.2 | 5.3 | -7 | 2.4 | False |
| BTC | opening_range | S=ny trend-filter limit | 303 | -0.021 | 0.96 | 256 | 1.67 | 40.6 | -0.016 | 0.98 | -0.16 | -7 | -23.7 | 16.7 | -6.2 | -3 | 5.2 | False |
| BTC | squeeze_1h | N=12 trend-filter limit | 76 | 0.346 | 1.97 | 33 | 0.22 | 42.4 | -0.03 | 0.94 | -0.14 | -1.2 | -8.1 | 21.5 | 6.4 | -4.9 | -2.5 | False |
| SOL | ema_pullback_1h | R=70 no-filter limit | 1066 | 0.031 | 1.06 | 1134 | 7.41 | 37.9 | -0.033 | 0.93 | -1 | -36.2 | -46.7 | 8.6 | -8 | -15.7 | -14.2 | False |
| SOL | rsi_divergence | L=45 no-filter limit | 204 | 0.012 | 1.02 | 239 | 1.56 | 37.7 | -0.044 | 0.91 | -0.6 | -11.3 | -23.3 | 7.1 | -16.0 | 1.7 | 3.8 | False |
| SOL | cascade_follow | K=4 trend-filter market | 40 | -0.062 | 0.91 | 46 | 0.3 | 41.3 | -0.045 | 0.93 | -0.21 | -2.5 | -8.7 | 14.3 | -6.8 | 1.2 | 3.5 | False |
| SOL | weekend_break | vol=False no-filter market | 104 | -0.047 | 0.81 | 113 | 0.74 | 31.0 | -0.046 | 0.84 | -0.72 | -5.3 | -8.9 | 11.3 | -1.2 | 1 | -5 | False |
| BTC | ema_pullback_1h | R=70 trend-filter limit | 907 | -0.087 | 0.84 | 662 | 4.33 | 34.7 | -0.052 | 0.9 | -1.07 | -32.7 | -45.0 | 14.9 | -10.1 | -23.9 | -0.5 | False |
| ETH | opening_range | S=ny no-filter limit | 963 | -0.106 | 0.83 | 824 | 5.39 | 40.3 | -0.053 | 0.91 | -1.12 | -40.1 | -56.3 | 13.8 | -27.1 | -35.0 | 18.4 | False |
| SOL | funding_fade | P=99 no-filter limit | 68 | 0.041 | 1.09 | 98 | 0.64 | 39.8 | -0.072 | 0.87 | -0.65 | -7.3 | -17.1 | 8.1 | 2.8 | -5 | -4.9 | False |
| ETH | flush_fade | K=3 trend-filter limit | 225 | -0.061 | 0.88 | 114 | 0.75 | 33.3 | -0.088 | 0.85 | -0.77 | -10.2 | -17.2 | 12.2 | -4 | -7.6 | 1.6 | False |
| BTC | prior_day_sweep | C=0.7 no-filter limit | 649 | -0.014 | 0.97 | 563 | 3.68 | 38.7 | -0.091 | 0.83 | -1.89 | -42.4 | -47.0 | 15.6 | 0.3 | -14.3 | -37.5 | False |
| BTC | flush_fade | K=4 no-filter limit | 297 | -0.013 | 0.97 | 125 | 0.82 | 35.2 | -0.093 | 0.82 | -0.95 | -11.6 | -16.2 | 15.8 | -2.9 | -8.5 | -0.2 | False |
| SOL | prior_day_sweep | C=0.5 trend-filter limit | 180 | 0.033 | 1.06 | 184 | 1.2 | 39.1 | -0.107 | 0.81 | -1.26 | -18.9 | -28.4 | 10.1 | -16.4 | -3.5 | 0.2 | False |
| SOL | failed_break | N=48 trend-filter limit | 118 | -0.074 | 0.86 | 136 | 0.89 | 34.6 | -0.127 | 0.77 | -1.28 | -16.6 | -21.9 | 8.9 | -10.9 | -3 | -3.4 | False |
| ETH | ema_pullback_1h | R=60 no-filter limit | 1158 | -0.069 | 0.88 | 986 | 6.44 | 34.0 | -0.128 | 0.77 | -3.38 | -73.5 | -79.2 | 12.2 | -12.3 | -78.0 | -35.6 | False |
| ETH | cascade_follow | K=4 trend-filter limit | 71 | 0.086 | 1.16 | 60 | 0.39 | 41.7 | -0.132 | 0.79 | -0.81 | -8 | -13.2 | 17.6 | -5.2 | 2.9 | -5.6 | False |
| ETH | failed_break | N=20 no-filter limit | 904 | -0.088 | 0.84 | 788 | 5.15 | 34.9 | -0.132 | 0.77 | -3.29 | -66.3 | -71.0 | 11.0 | -72.8 | -15.6 | -15.5 | False |
| ETH | vwap_fade | K=2 trend-filter limit | 132 | -0.154 | 0.75 | 118 | 0.77 | 38.1 | -0.139 | 0.78 | -1.17 | -15.9 | -20.2 | 13.6 | -3 | -7.8 | -5.5 | False |
| SOL | vwap_fade | K=2 no-filter limit | 513 | -0.11 | 0.81 | 572 | 3.74 | 39.3 | -0.147 | 0.77 | -2.76 | -58.8 | -62.1 | 11.7 | -38.7 | -23.2 | -22.2 | False |
| ETH | rsi_divergence | L=45 trend-filter limit | 44 | 0.057 | 1.11 | 28 | 0.18 | 42.9 | -0.149 | 0.66 | -0.93 | -4.2 | -6.6 | 14.4 | -0.9 | -1.5 | -1.7 | False |
| BTC | cascade_follow | K=4 no-filter limit | 261 | -0.145 | 0.77 | 235 | 1.54 | 40.9 | -0.149 | 0.78 | -1.64 | -31.1 | -30.3 | 22.1 | -18.4 | -7.2 | -9.4 | False |
| ETH | prior_day_sweep | C=0.5 trend-filter limit | 231 | 0.046 | 1.09 | 193 | 1.26 | 38.9 | -0.15 | 0.74 | -1.94 | -26.0 | -32.8 | 13.1 | -11.3 | -11.8 | -6 | False |
| SOL | btc_leads | K=1.5 trend-filter limit | 42 | 0.078 | 1.18 | 38 | 0.25 | 28.9 | -0.169 | 0.67 | -1.04 | -6.4 | -12.6 | 10.7 | -6.4 | -4.1 | 4.1 | False |
| BTC | vwap_fade | K=2 no-filter limit | 690 | -0.25 | 0.61 | 654 | 4.27 | 39.9 | -0.186 | 0.72 | -3.75 | -72.0 | -71.7 | 20.3 | -55.3 | -29.8 | -36.7 | False |
| SOL | flush_fade | K=4 trend-filter limit | 51 | 0.093 | 1.22 | 29 | 0.19 | 24.1 | -0.307 | 0.39 | -2.26 | -8.6 | -10.5 | 16.5 | -1.8 | -3.3 | -3.9 | False |
| BTC | funding_fade | P=99 no-filter limit | 62 | -0.093 | 0.83 | 51 | 0.33 | 29.4 | -0.337 | 0.47 | -2.55 | -16.0 | -16.8 | 19.8 | -3.5 | -8.8 | -4.9 | False |
| BTC | rsi_divergence | L=45 trend-filter limit | 39 | 0.033 | 1.07 | 39 | 0.25 | 25.6 | -0.358 | 0.44 | -2.3 | -13.2 | -15.2 | 25.1 | -3.7 | -9.7 | -0.6 | False |

## By setup (average over coins of the picked variant's out-of-sample R)
| setup | coins_pass | mean_OOS_avg_R | OOS_trades |
|---|---|---|---|
| squeeze_1h | 0 | 0.0547 | 141 |
| donchian_4h | 0 | 0.041 | 455 |
| weekend_break | 0 | 0.0333 | 263 |
| btc_leads | 0 | 0.017 | 102 |
| opening_range | 0 | -0.00267 | 1303 |
| ema_pullback_1h | 0 | -0.071 | 2782 |
| failed_break | 0 | -0.0797 | 1074 |
| cascade_follow | 0 | -0.109 | 341 |
| prior_day_sweep | 0 | -0.116 | 940 |
| funding_fade | 0 | -0.133 | 210 |
| vwap_fade | 0 | -0.157 | 1344 |
| flush_fade | 0 | -0.163 | 268 |
| rsi_divergence | 0 | -0.184 | 306 |

## Walk-forward (top 3 by out-of-sample R, none passed)
| coin | setup | year | picked | trades | sum_R | avg_R |
|---|---|---|---|---|---|---|
| ETH | btc_leads | 2021 | 1.5 filter=False market | 28 | -5.1 | -0.182 |
| ETH | btc_leads | 2022 | 1.5 filter=False market | 10 | 1 | 0.103 |
| ETH | btc_leads | 2023 | 1.5 filter=False market | 32 | 3.8 | 0.117 |
| ETH | btc_leads | 2024 | 1.5 filter=False limit | 31 | 9.3 | 0.299 |
| ETH | btc_leads | 2025 | 1.5 filter=False limit | 25 | -2 | -0.08 |
| ETH | btc_leads | 2026 | 1.5 filter=False limit | 8 | 5.7 | 0.717 |
| SOL | squeeze_1h | 2022 | 6 filter=True limit | 27 | 7.2 | 0.267 |
| SOL | squeeze_1h | 2023 | 6 filter=True limit | 22 | -0.4 | -0.017 |
| SOL | squeeze_1h | 2024 | 6 filter=True market | 23 | -4.7 | -0.204 |
| SOL | squeeze_1h | 2025 | 6 filter=True limit | 20 | 3.4 | 0.168 |
| SOL | squeeze_1h | 2026 | 6 filter=True market | 24 | 10.5 | 0.439 |
| BTC | weekend_break | 2022 | False filter=True limit | 18 | -0.9 | -0.05 |
| BTC | weekend_break | 2023 | False filter=True limit | 9 | -0.1 | -0.011 |
| BTC | weekend_break | 2024 | True filter=True limit | 20 | 3.4 | 0.172 |
| BTC | weekend_break | 2025 | True filter=True limit | 15 | 1 | 0.069 |
| BTC | weekend_break | 2026 | False filter=True limit | 7 | -1.1 | -0.157 |

## Portfolio: NOT passing: the best 3 by out-of-sample R, for illustration only
Members: ETH btc_leads (K=1.5 no-filter limit), SOL squeeze_1h (N=6 trend-filter market), BTC weekend_break (vol=True trend-filter limit)
Max 2 open positions, daily -3% stop on new entries, kill switch -15% (1%) / -35% (3%).
| sample | risk | trades | return_pct | max_dd_pct | kill_switch |
|---|---|---|---|---|---|
| IS | 1% / 5x | 209 | 11.1 | -12.3 | False |
| IS | 3% / 10x | 204 | 28.0 | -29.1 | False |
| OOS | 1% / 5x | 172 | 30.9 | -12.6 | False |
| OOS | 3% / 10x | 169 | 98.7 | -33.7 | False |

## Post-hoc look (NOT pre-registered): 4h Donchian pooled across BTC, ETH, SOL
It was the only setup positive on all three coins both in- and out-of-sample, so it is worth a second look,
but choosing it after seeing the results is exactly the kind of selection the pass rules guard against.
Members: BTC (N=55 trend-filter limit), ETH (N=55 trend-filter limit), SOL (N=20 trend-filter limit)
| sample | trades | win_rate | avg_R | pf | t_stat | return_pct | max_dd_pct | fees_pct_of_gross_wins |
|---|---|---|---|---|---|---|---|---|
| IS | 512 | 41.0 | 0.047 | 1.24 | 1.84 | 26.4 | -6.4 | 7.1 |
| OOS | 455 | 40.0 | 0.04 | 1.2 | 1.49 | 18.9 | -7 | 7.6 |

As a portfolio (max 2 open, same limits as above):
| sample | risk | trades | return_pct | max_dd_pct | kill_switch |
|---|---|---|---|---|---|
| IS | 1% / 5x | 482 | 25.2 | -8.1 | False |
| IS | 3% / 10x | 482 | 85.3 | -22.6 | False |
| OOS | 1% / 5x | 410 | 13.3 | -7.4 | False |
| OOS | 3% / 10x | 410 | 38.6 | -20.9 | False |

Base rate: 24% of all 304 variants had a positive out-of-sample average R.

Full grid: `grid.csv` (every variant, in- and out-of-sample). Trades: `trades.csv.gz`.
