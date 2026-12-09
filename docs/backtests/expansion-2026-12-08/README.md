# 4h breakout on more coins (pre-registered 8 Dec 2026)

Rule unchanged from the live id_donchian4h (55-bar 4h breakout, trend filter, limit entry, 72h max hold).
Hyperliquid fees, Binance funding, slippage 3+0.5 bps (BTC/ETH/SOL) or 5+2 bps (new coins).
In-sample = start to 2023-12-31, out-of-sample = 2024-01-01 to 2026-12-07. No tuning per coin.

Pass (pre-registered): >= 60 trades, average R > 0 in both periods, whole-period profit factor >= 1.10.
Passing new coins: **BNB, DOGE**.
Untestable: none.

## Per coin
| coin | group | IS_trades | IS_avg_R | IS_pf | OOS_trades | OOS_per_week | OOS_avg_R | OOS_pf | OOS_t_stat | OOS_max_dd_pct | ALL_trades | ALL_avg_R | ALL_pf | PASS |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | core | 160 | 0.055 | 1.26 | 147 | 0.96 | 0.047 | 1.23 | 0.95 | -6.3 | 307 | 0.051 | 1.24 | True |
| ETH | core | 175 | 0.016 | 1.09 | 127 | 0.83 | 0.047 | 1.23 | 0.91 | -3.9 | 302 | 0.029 | 1.15 | True |
| SOL | core | 145 | 0.069 | 1.36 | 135 | 0.88 | 0.039 | 1.21 | 0.81 | -5.5 | 280 | 0.054 | 1.29 | True |
| ZEC | new | 144 | -0.051 | 0.77 | 126 | 0.82 | 0.044 | 1.21 | 0.79 | -4.3 | 270 | -0.006 | 0.97 | False |
| NEAR | new | 123 | 0.082 | 1.46 | 134 | 0.88 | -0 | 1 | -0.01 | -5.2 | 257 | 0.039 | 1.21 | False |
| XRP | new | 118 | -0.005 | 0.98 | 131 | 0.86 | -0.006 | 0.98 | -0.11 | -6.7 | 249 | -0.005 | 0.98 | False |
| XMR | new | 150 | -0.106 | 0.55 | 128 | 0.84 | -0.125 | 0.55 | -2.76 | -15.3 | 278 | -0.115 | 0.55 | False |
| AAVE | new | 104 | 0.007 | 1.04 | 144 | 0.94 | -0.04 | 0.81 | -0.94 | -6.3 | 248 | -0.02 | 0.9 | False |
| ADA | new | 157 | 0 | 1 | 141 | 0.92 | -0.042 | 0.81 | -0.96 | -7.8 | 298 | -0.02 | 0.91 | False |
| BNB | new | 173 | 0.032 | 1.15 | 131 | 0.86 | 0.098 | 1.47 | 1.65 | -3.8 | 304 | 0.06 | 1.28 | True |
| DOGE | new | 106 | 0.157 | 1.72 | 114 | 0.75 | 0.016 | 1.09 | 0.34 | -6 | 220 | 0.084 | 1.41 | True |
| UNI | new | 116 | 0.023 | 1.11 | 115 | 0.75 | -0.019 | 0.91 | -0.41 | -9.2 | 231 | 0.002 | 1.01 | False |
| LINK | new | 165 | -0.037 | 0.84 | 129 | 0.84 | -0.019 | 0.91 | -0.38 | -8.3 | 294 | -0.029 | 0.87 | False |

## Portfolio
| coins | period | rules | trades | per_week | return_pct | annual_pct | max_dd_pct | kill_switch |
|---|---|---|---|---|---|---|---|---|
| BTC+ETH+SOL (today) | ALL | 1% risk, max 2 open | 822 | 2.45 | 38.4 | 5.2 | -8.2 | False |
| BTC+ETH+SOL (today) | ALL | 1% risk, 1 per coin, max 4 open | 889 | 2.65 | 45.7 | 6 | -8.2 | False |
| BTC+ETH+SOL (today) | ALL | 3% risk, max 2 open | 822 | 2.45 | 139.7 | 14.6 | -22.9 | False |
| BTC+ETH+SOL (today) | ALL | 3% risk, 1 per coin, max 3 open | 889 | 2.65 | 175.9 | 17.1 | -22.9 | False |
| BTC+ETH+SOL (today) | OOS | 1% risk, max 2 open | 369 | 2.41 | 15.9 | 5.2 | -6.9 | False |
| BTC+ETH+SOL (today) | OOS | 1% risk, 1 per coin, max 4 open | 409 | 2.67 | 18.7 | 6 | -6.6 | False |
| BTC+ETH+SOL (today) | OOS | 3% risk, max 2 open | 369 | 2.41 | 48.4 | 14.4 | -19.5 | False |
| BTC+ETH+SOL (today) | OOS | 3% risk, 1 per coin, max 3 open | 409 | 2.67 | 58.2 | 16.9 | -18.8 | False |
| + passing new coins | ALL | 1% risk, max 2 open | 1142 | 3.41 | 67.8 | 8.4 | -8.2 | False |
| + passing new coins | ALL | 1% risk, 1 per coin, max 4 open | 1383 | 4.13 | 101.8 | 11.6 | -8.2 | False |
| + passing new coins | ALL | 3% risk, max 2 open | 1141 | 3.41 | 293.2 | 23.8 | -22.8 | False |
| + passing new coins | ALL | 3% risk, 1 per coin, max 3 open | 1305 | 3.9 | 395.2 | 28.3 | -23.3 | False |
| + passing new coins | OOS | 1% risk, max 2 open | 493 | 3.22 | 26.1 | 8.2 | -7.6 | False |
| + passing new coins | OOS | 1% risk, 1 per coin, max 4 open | 634 | 4.14 | 35.9 | 11.0 | -8.3 | False |
| + passing new coins | OOS | 3% risk, max 2 open | 492 | 3.22 | 88.3 | 24.1 | -20.7 | False |
| + passing new coins | OOS | 3% risk, 1 per coin, max 3 open | 587 | 3.84 | 83.0 | 22.9 | -24.2 | False |

Average pairwise correlation of daily returns (2024-2026, portfolio coins): 0.74.
Average pairwise correlation of the setup's daily R across those coins: 0.10.
