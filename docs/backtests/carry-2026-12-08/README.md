# Funding carry, long spot + short perp (pre-registered 8 Dec 2026)

Costs: spot 0.25% a side (UK retail exchange), Hyperliquid perp 0.045% a side, 3 bps slippage per leg.
Capital = $1 spot + $0.50 perp margin per $1 hedged; returns are on that capital. Basis risk included
(Binance spot vs perp 1h closes). Income = Hyperliquid hourly funding where it exists, else Binance funding.
Variant picked on 2020-07..2023-12, judged on 2024-01..2026-12.

## Funding backdrop
| coin | hl_funding_from | avg_funding_2024_26_pct_yr | hours_negative_2024_26_pct |
|---|---|---|---|
| BTC | 2023-05-12 | 13.7 | 11.0 |
| ETH | 2023-05-12 | 12.3 | 14.0 |
| SOL | 2023-05-12 | 11.7 | 22.0 |
| XRP | 2023-06-18 | 10.1 | 19.0 |
| DOGE | 2023-05-12 | 17.5 | 15.0 |

## Verdict per coin
"Clearly works" = out-of-sample >= 5% a year on capital, drawdown better than -10%, positive in 2024, 2025 and 2026,
and better than always-on.
| coin | picked | IS_annual_pct | OOS_annual_pct | OOS_max_dd_pct | OOS_2024 | OOS_2025 | OOS_2026 | OOS_time_in_pct | OOS_entries | topups_needed | always_on_OOS_annual_pct | always_on_OOS_max_dd_pct | CLEARLY_WORKS |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| BTC | enter>10% exit<0% | 9.9 | 8.9 | -0.6 | 18.1 | 6.6 | 2 | 82.0 | 4 | 2 | 9.7 | -0.1 | False |
| ETH | enter>10% exit<0% | 12.9 | 6.7 | -0.7 | 14.8 | 3.5 | 1.6 | 74.0 | 7 | 4 | 8.1 | -0.3 | False |
| SOL | enter>10% exit<0% | 8.3 | 6.9 | -1.5 | 19.0 | 2.1 | 0.1 | 61.0 | 9 | 3 | 7.8 | -1.9 | False |
| XRP | enter>10% exit<0% | 11.4 | 6 | -0.6 | 11.0 | 5.9 | 1 | 66.0 | 6 | 2 | 6.3 | -1.3 | False |
| DOGE | enter>20% exit<0% | 12.7 | 9.7 | -0.9 | 26.9 | 2.4 | 0.9 | 56.0 | 4 | 1 | 11.7 | -0.5 | False |

## Perp-only (short Hyperliquid, long Binance on the funding spread): information only, not available to UK retail
| coin | from | annual_pct | max_dd_pct |
|---|---|---|---|
| BTC | 2023-06-12 | 4.3 | -0.4 |
| ETH | 2023-06-12 | 3.6 | -0.5 |
| SOL | 2023-06-12 | 5.5 | -0.7 |
| XRP | 2023-06-25 | 2.5 | -0.6 |
| DOGE | 2023-06-12 | 8.1 | -0.8 |

All variants: `grid.csv`.
