# Backtest summary

Period 2020-07-01 to 2026-12-05. Venue rules/fees: hyperliquid. Prices: Binance futures. Start 200 USD. No AI.

Buy & hold BTC over the whole period: +372.4% (max drawdown -77.3%).
BTC by year: 2020 bull +216% | 2021 bull +60% | 2022 bear -64% | 2023 bull +156% | 2024 bull +121% | 2025 sideways -6% | 2026 bear -51%

## Whole period, one continuous run per config

```
                                             config  trades  trades_per_month  win_rate  avg_R  profit_factor  return_pct  max_drawdown_pct   fees  funding  limit_fill_rate  kill_switch_hits
  vol_breakout|fixed_3R|limit|standard|daily_filter     856              11.1      29.6  0.082           1.05        46.6             -39.2 113.43    16.58             82.8                 9
          both|fixed_3R|limit|standard|daily_filter    1418              18.4      28.6  0.036           1.01        23.4             -59.9 148.95    45.41             80.9                18
vol_breakout|trail_3atr|limit|standard|daily_filter     776              10.1      37.2  0.026           1.05        14.5             -30.3  47.57     7.29             87.5                 3
             vol_breakout|trail_3atr|limit|standard    1456              18.9      36.7  0.005           1.00        -2.2             -43.3  78.19     2.11             86.6                 7
               vol_breakout|fixed_3R|limit|standard    1505              19.5      28.4  0.021           1.00        -3.6             -62.4 143.94     2.46             81.2                16
vol_breakout|trail_2atr|limit|standard|daily_filter     907              11.8      35.3 -0.008           0.94       -18.4             -47.0  69.92     4.64             85.1                 5
        both|trail_3atr|limit|standard|daily_filter    1672              21.7      34.9 -0.011           0.96       -26.2             -58.4  81.85    18.17             81.4                 8
   trend_htf|trail_3atr|limit|standard|daily_filter    1330              17.2      35.3 -0.023           0.93       -32.2             -58.1  58.44    13.68             80.3                10
                     both|trail_3atr|limit|standard    2770              35.9      35.3 -0.009           0.96       -37.8             -66.4 114.28     7.51             81.2                16
                trend_htf|trail_3atr|limit|standard    2164              28.0      34.9 -0.022           0.93       -46.8             -70.5  82.24     7.72             80.4                16
             vol_breakout|trail_2atr|limit|standard    1694              22.0      34.9 -0.029           0.90       -48.8             -59.7 111.88     0.86             83.9                10
     trend_htf|fixed_3R|limit|standard|daily_filter     985              12.8      26.2 -0.045           0.91       -50.0             -72.2  46.68    19.00             80.6                17
   trend_htf|trail_2atr|limit|standard|daily_filter    2030              26.3      34.2 -0.022           0.92       -50.8             -69.6 115.22    12.10             81.2                13
        both|trail_2atr|limit|standard|daily_filter    2507              32.5      34.0 -0.036           0.90       -69.0             -83.9 133.83    14.01             81.7                16
                       both|fixed_3R|limit|standard    2190              28.4      26.8 -0.032           0.95       -70.0             -89.1 114.42    13.37             81.7                34
                  trend_htf|fixed_3R|limit|standard    1614              20.9      25.8 -0.057           0.90       -73.1             -87.3  55.38    10.39             79.6                26
                trend_htf|trail_2atr|limit|standard    3323              43.1      33.0 -0.035           0.90       -80.5             -90.1 140.33     5.45             81.0                22
                     both|trail_2atr|limit|standard    4026              52.2      32.9 -0.048           0.89       -90.5             -95.2 145.50     5.09             81.4                29
```

## Return % by calendar year (each year starts fresh at the starting balance)

```
year                                                 2020  2021  2022  2023  2024  2025  2026  years_positive
config                                                                                                       
vol_breakout|trail_3atr|limit|standard|daily_filter   3.4   3.3   8.3 -13.8  16.7 -19.4  25.6               5
vol_breakout|trail_3atr|limit|standard                2.9   2.3  -3.9 -19.1  13.9 -13.2  20.0               4
vol_breakout|trail_2atr|limit|standard|daily_filter  14.2   2.1 -10.8 -13.9   2.8 -22.4  15.6               4
both|trail_3atr|limit|standard                        5.5   8.7 -27.0 -25.9  13.9 -24.8  10.9               4
vol_breakout|fixed_3R|limit|standard|daily_filter    37.7  22.5 -12.6  -9.9  26.2 -22.4   7.2               4
both|fixed_3R|limit|standard|daily_filter            53.4  39.1 -13.1 -30.1  16.7 -25.5   6.9               4
both|trail_3atr|limit|standard|daily_filter          16.1   8.8 -14.4 -20.9   7.7 -23.5  -0.3               3
vol_breakout|trail_2atr|limit|standard               11.7  -0.9 -14.2 -18.6   1.3 -30.9   4.2               3
vol_breakout|fixed_3R|limit|standard                 13.3  26.1 -18.2 -36.9  21.4  -1.9   0.0               3
trend_htf|trail_3atr|limit|standard|daily_filter      8.6   2.5 -21.1  -8.3  -5.5 -15.1  -1.2               2
both|fixed_3R|limit|standard                          9.7  62.0 -40.8 -48.0  -9.9 -27.3  -9.3               2
trend_htf|trail_3atr|limit|standard                  -4.9  14.1 -21.3 -13.9  -0.3 -19.0  12.8               2
trend_htf|fixed_3R|limit|standard|daily_filter       10.0  -6.1  -8.6 -21.7 -20.9 -19.2   4.5               2
both|trail_2atr|limit|standard|daily_filter          20.3   5.6 -30.6 -35.1  -3.7 -33.1  -8.5               2
both|trail_2atr|limit|standard                       11.8   6.8 -54.2 -53.1 -11.6 -55.3  -9.9               2
trend_htf|trail_2atr|limit|standard|daily_filter      4.8   8.1 -19.4 -23.4 -11.1 -15.3 -11.3               2
trend_htf|trail_2atr|limit|standard                  -1.4  21.6 -36.2 -45.4  -3.1 -43.4 -13.6               1
trend_htf|fixed_3R|limit|standard                    -2.7  -0.2 -31.5 -38.4  -7.5 -14.6  -8.8               0
```

## Walk-forward (each year trade the config that had done best in all previous years)

```
year                                            picked  prior_growth_x  return_pct  max_drawdown_pct  trades  btc_hold_pct
2021         both|fixed_3R|limit|standard|daily_filter            1.53        39.1             -21.0     188          59.5
2022         both|fixed_3R|limit|standard|daily_filter            2.13       -13.1             -26.5     244         -64.2
2023         both|fixed_3R|limit|standard|daily_filter            1.85       -30.1             -44.6     211         155.6
2024 vol_breakout|fixed_3R|limit|standard|daily_filter            1.33        26.2              -9.3     130         120.9
2025 vol_breakout|fixed_3R|limit|standard|daily_filter            1.68       -22.4             -24.9     136          -6.4
2026 vol_breakout|fixed_3R|limit|standard|daily_filter            1.30         7.2             -12.2     128         -50.7
```
