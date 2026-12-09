# Cross-venue perp funding spread, futures only (pre-registered addendum, 8 Dec 2026)

Short the perp on the venue paying more funding, long the same size on the other. Hyperliquid vs Binance and vs
Bybit (OKX's API serves only ~3 months of funding history: untestable). Fees both legs both sides, 3 bps slippage per
leg, $0.50 margin per venue per $1 hedged (returns on $1 capital), legs resized at 25% drift. Not modelled: price
differences between the two venues' perps. Tuned 2023-06..2024-12, judged 2025-01..2026-12.
Pass: >= 5% a year, drawdown better than -5%, positive in 2025 and 2026.

## Funding spread backdrop (2025-2026)
| coin | vs | data_from | avg_spread_2025_26_pct_yr | avg_abs_7d_spread_pct_yr |
|---|---|---|---|---|
| BTC | binance | 2023-06-01 | 3.9 | 4.5 |
| BTC | bybit | 2023-06-01 | 4.2 | 4.6 |
| ETH | binance | 2023-06-01 | 3.6 | 4.6 |
| ETH | bybit | 2023-06-01 | 3.5 | 4.7 |
| SOL | binance | 2023-06-01 | 3.1 | 4.9 |
| SOL | bybit | 2023-06-01 | 2.1 | 5.2 |
| XRP | binance | 2023-06-18 | 3.5 | 6.2 |
| XRP | bybit | 2023-06-18 | 2.8 | 6.4 |
| DOGE | binance | 2023-06-01 | 3.5 | 5.5 |
| DOGE | bybit | 2023-06-01 | 3.5 | 5.6 |

## Verdict
| coin | vs | picked | IS_annual_pct | OOS_annual_pct | OOS_max_dd_pct | OOS_2025 | OOS_2026 | OOS_entries | topups_needed | PASS |
|---|---|---|---|---|---|---|---|---|---|---|
| BTC | binance | enter>10% exit<2% | 9.6 | 1.1 | -0.4 | 2.2 | 0 | 3 | 0 | False |
| BTC | bybit | enter>10% exit<2% | 9 | 1.3 | -0.4 | 2.6 | 0 | 2 | 0 | False |
| ETH | binance | enter>10% exit<2% | 8.7 | 0.2 | -0.6 | 0.3 | 0.1 | 6 | 0 | False |
| ETH | bybit | enter>10% exit<2% | 9.2 | -0 | -0.8 | 0.1 | -0.1 | 5 | 0 | False |
| SOL | binance | enter>10% exit<2% | 15.0 | 0.2 | -1 | 0.5 | -0.2 | 10 | 0 | False |
| SOL | bybit | enter>10% exit<2% | 12.8 | -0.4 | -1.3 | -1.1 | 0.2 | 13 | 0 | False |
| XRP | binance | enter>10% exit<2% | 5.7 | 1.6 | -1 | 2.6 | 0.5 | 11 | 0 | False |
| XRP | bybit | enter>10% exit<2% | 3.8 | 1.9 | -0.9 | 2.4 | 1.3 | 11 | 1 | False |
| DOGE | binance | enter>10% exit<5% | 29.1 | -0.4 | -1.6 | 0.3 | -1 | 11 | 0 | False |
| DOGE | bybit | enter>10% exit<2% | 26.3 | 0.4 | -1.3 | -0.5 | 1.2 | 8 | 0 | False |

UK note: Binance and Bybit derivatives generally aren't available to UK retail users; paper only.
All variants: `grid.csv`.
