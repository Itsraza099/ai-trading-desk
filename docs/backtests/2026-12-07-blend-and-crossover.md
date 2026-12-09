# Daily variants: 50/100/200 blend and 10/40 crossover (7 Dec 2026)

Both variants were declared in code (commit 4591d39) before this run. Script: scripts/compare_daily_variants.py

```
                            total_return_pct  cagr_pct  max_drawdown_pct  return_per_drawdown  trades_per_year  fees  funding kill_-25%_hit
variant                                                                                                                                    
sma200|long_flat                       174.5      17.0             -17.3                 0.98              7.0   6.8     52.2         False
sma50|long_flat                        558.6      34.1             -39.7                 0.86             19.3  32.7    174.8          True
blend_50_100_200|long_flat             327.8      25.4             -29.3                 0.87             41.5  20.2    111.3          True
x10_40|long_flat                       258.2      21.9             -38.4                 0.57             10.0  15.8    142.3          True
hold_BTC                               402.6      28.5             -76.7                 0.37              0.0   NaN      NaN           NaN
                             2020  2021  2022   2023   2024  2025  2026
sma200|long_flat             29.7   1.2  -1.6   48.7   20.4   4.6  13.4
sma50|long_flat              78.6  15.6 -28.1   98.7   45.5  18.3  29.8
blend_50_100_200|long_flat   66.3   7.6 -19.1   83.0   23.1   7.6  22.0
x10_40|long_flat             93.0  28.5 -28.2   59.3    6.5   8.5   9.2
hold_BTC                    213.6  59.6 -64.2  155.9  121.1  -6.4 -47.0
WF original 8 {'total_return_pct': np.float64(67.9), 'cagr_pct': np.float64(9.1), 'max_drawdown_pct': -40.0, 'return_per_drawdown': np.float64(0.23)} [('2021', 'sma100'), ('2022', 'donchian20'), ('2023', 'sma100'), ('2024', 'sma200'), ('2025', 'sma200'), ('2026', 'sma200')]
WF 8 + blend + x10_40 {'total_return_pct': np.float64(111.4), 'cagr_pct': np.float64(13.5), 'max_drawdown_pct': -37.0, 'return_per_drawdown': np.float64(0.36)} [('2021', 'x10_40'), ('2022', 'x10_40'), ('2023', 'sma100'), ('2024', 'sma200'), ('2025', 'sma200'), ('2026', 'sma200')]
WF all 12 {'total_return_pct': np.float64(49.8), 'cagr_pct': np.float64(7.1), 'max_drawdown_pct': -37.0, 'return_per_drawdown': np.float64(0.19)} [('2021', 'x10_40'), ('2022', 'x10_40'), ('2023', 'donchian20f'), ('2024', 'sma200'), ('2025', 'sma200'), ('2026', 'sma200')]
2021-> fixed sma200|long_flat {'total_return_pct': np.float64(111.7), 'cagr_pct': np.float64(13.5), 'max_drawdown_pct': -17.3, 'return_per_drawdown': np.float64(0.78)}
2021-> fixed sma50|long_flat {'total_return_pct': np.float64(268.8), 'cagr_pct': np.float64(24.6), 'max_drawdown_pct': -39.7, 'return_per_drawdown': np.float64(0.62)}
2021-> fixed blend_50_100_200|long_flat {'total_return_pct': np.float64(157.3), 'cagr_pct': np.float64(17.3), 'max_drawdown_pct': -29.3, 'return_per_drawdown': np.float64(0.59)}
2021-> fixed x10_40|long_flat {'total_return_pct': np.float64(85.6), 'cagr_pct': np.float64(11.0), 'max_drawdown_pct': -38.4, 'return_per_drawdown': np.float64(0.29)}
2021-> fixed hold_BTC {'total_return_pct': np.float64(58.2), 'cagr_pct': np.float64(8.0), 'max_drawdown_pct': -76.7, 'return_per_drawdown': np.float64(0.1)}
rebound 2020-07-01 {'sma200': np.float64(29.7), 'sma50': np.float64(19.3), 'blend_50_100_200': np.float64(25.4), 'x10_40': np.float64(30.5), 'hold_BTC': np.float64(17.4)}
rebound 2022-11-21 {'sma200': np.float64(6.4), 'sma50': np.float64(31.2), 'blend_50_100_200': np.float64(20.9), 'x10_40': np.float64(12.9), 'hold_BTC': np.float64(53.8)}
rebound 2024-08-05 {'sma200': np.float64(-1.6), 'sma50': np.float64(-1.0), 'blend_50_100_200': np.float64(-1.3), 'x10_40': np.float64(-10.8), 'hold_BTC': np.float64(27.3)}
rebound 2025-04-08 {'sma200': np.float64(2.6), 'sma50': np.float64(13.5), 'blend_50_100_200': np.float64(8.3), 'x10_40': np.float64(20.9), 'hold_BTC': np.float64(41.8)}
```
