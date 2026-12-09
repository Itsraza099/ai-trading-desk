# Backtest summary

Period 2020-03-01 to 2026-12-05. Venue rules/fees: hyperliquid. Prices: Binance futures. Start 200 USD. No AI.

Buy & hold BTC over the whole period: +419.8% (max drawdown -77.3%).
BTC by year: 2020 bull +239% | 2021 bull +60% | 2022 bear -64% | 2023 bull +156% | 2024 bull +121% | 2025 sideways -6% | 2026 bear -49%

## Whole period, one continuous run per config

```
                                   config  trades  trades_per_month  win_rate  avg_R  profit_factor  return_pct  max_drawdown_pct    fees  funding  limit_fill_rate  kill_switch_hits
     vol_breakout|fixed_3R|limit|standard    1619              19.9      28.8  0.042           1.02        28.5             -62.4  200.71     4.36             81.4                16
   vol_breakout|trail_3atr|limit|standard    1549              19.1      36.9  0.016           1.02        15.3             -43.3   96.45     3.20             86.4                 7
 vol_breakout|trail_3atr|limit|aggressive    1536              18.9      36.9  0.016           0.99       -20.1             -87.6  267.33     9.10             86.9                10
           both|trail_3atr|limit|standard    2908              35.8      35.6 -0.002           0.98       -24.7             -68.6  146.34     9.94             81.1                17
    vol_breakout|fixed_3R|market|standard    1875              23.1      28.7 -0.015           0.98       -37.1             -76.2  286.82     3.04              NaN                22
  vol_breakout|trail_3atr|market|standard    1694              20.9      35.5 -0.022           0.94       -37.2             -57.3  123.46     2.96              NaN                10
   vol_breakout|trail_2atr|limit|standard    1798              22.2      35.4 -0.017           0.94       -39.4             -59.4  134.46     1.41             83.9                10
      trend_htf|trail_3atr|limit|standard    2268              27.9      35.0 -0.014           0.95       -39.5             -70.3   97.26     9.22             80.6                16
          both|trail_3atr|market|standard    3180              39.2      34.5 -0.023           0.94       -61.5             -80.2  179.77    10.12              NaN                21
             both|fixed_3R|limit|standard    2299              28.3      27.2 -0.017           0.97       -61.5             -89.3  153.11    18.14             81.8                35
   vol_breakout|fixed_3R|limit|aggressive    1612              19.9      28.6  0.037           0.99       -67.5             -97.9  821.72    17.13             85.3                24
     trend_htf|trail_3atr|market|standard    2479              30.5      33.8 -0.039           0.91       -67.6             -83.5  127.53    10.51              NaN                18
  vol_breakout|trail_2atr|market|standard    2088              25.7      35.4 -0.060           0.86       -73.0             -77.0  156.41     0.91              NaN                13
        trend_htf|fixed_3R|limit|standard    1681              20.7      25.6 -0.063           0.89       -76.8             -88.0   53.82    10.62             79.7                28
      trend_htf|trail_2atr|limit|standard    3494              43.0      33.3 -0.031           0.92       -79.1             -90.6  177.46     7.16             81.2                22
            both|fixed_3R|market|standard    2500              30.8      27.0 -0.057           0.94       -83.3             -93.4  181.76    15.59              NaN                40
vol_breakout|trail_3atr|market|aggressive    1684              20.7      35.5 -0.019           0.95       -85.5             -94.8  290.28     6.85              NaN                12
         both|trail_3atr|limit|aggressive    2869              35.3      35.6 -0.001           0.98       -86.3             -98.6  410.01    38.38             81.5                23
       trend_htf|fixed_3R|market|standard    1796              22.1      25.7 -0.094           0.86       -86.5             -90.3   68.85    10.32              NaN                30
 vol_breakout|trail_2atr|limit|aggressive    1810              22.3      35.4 -0.018           0.94       -88.1             -95.7  301.35     2.83             85.5                11
           both|trail_2atr|limit|standard    4370              53.8      33.2 -0.039           0.92       -88.6             -95.5  203.22     7.52             81.7                30
    trend_htf|trail_3atr|limit|aggressive    2230              27.5      34.8 -0.013           0.95       -89.8             -98.6  199.70    25.86             80.1                20
  vol_breakout|fixed_3R|market|aggressive    1823              22.5      29.3  0.000           0.99       -91.7             -99.3 1311.18    24.71              NaN                32
     trend_htf|trail_2atr|market|standard    3705              45.6      33.7 -0.062           0.88       -92.4             -95.1  184.22     7.09              NaN                27
          both|trail_2atr|market|standard    3703              45.6      34.2 -0.067           0.85       -93.2             -95.3  154.30     3.65              NaN                28
   trend_htf|trail_3atr|market|aggressive    2132              26.3      34.2 -0.038           0.92       -97.4             -99.2  181.10    22.61              NaN                20
        both|trail_3atr|market|aggressive    2769              34.1      34.9 -0.024           0.95       -97.4             -99.2  290.48    22.07              NaN                22
vol_breakout|trail_2atr|market|aggressive    1854              22.8      35.6 -0.057           0.91       -98.1             -98.7  277.13     1.74              NaN                15
    trend_htf|trail_2atr|limit|aggressive    2929              36.1      34.0 -0.021           0.95       -98.1             -99.5  297.28    17.83             81.0                21
   trend_htf|trail_2atr|market|aggressive    2253              27.8      34.7 -0.040           0.94       -98.1             -99.5  355.89    19.18              NaN                21
         both|trail_2atr|limit|aggressive    2819              34.7      33.7 -0.024           0.97       -98.3             -99.7  465.30    17.46             81.5                23
     trend_htf|fixed_3R|market|aggressive    1210              14.9      26.4 -0.068           0.89       -98.4             -99.3   93.37    24.07              NaN                24
      trend_htf|fixed_3R|limit|aggressive    1417              17.5      25.8 -0.044           0.89       -98.5             -99.3   63.21    16.66             79.0                26
           both|fixed_3R|limit|aggressive    2000              24.6      27.2 -0.015           0.98       -98.7             -99.9  501.70    83.00             82.1                39
        both|trail_2atr|market|aggressive    2551              31.4      35.5 -0.043           0.96       -99.1             -99.6  496.98    17.33              NaN                21
          both|fixed_3R|market|aggressive    1627              20.0      27.3 -0.048           0.96       -99.1             -99.7  295.15    35.37              NaN                35
```

## Return % by calendar year (each year starts fresh at the starting balance)

```
year                                        2020   2021  2022  2023  2024  2025  2026  years_positive
config                                                                                               
both|trail_3atr|limit|standard              36.5    8.7 -27.0 -25.9  13.9 -24.8  10.9               4
both|trail_3atr|limit|aggressive           108.4   25.6 -67.7 -63.8  19.6 -73.8  32.5               4
vol_breakout|trail_3atr|limit|standard      21.3    2.3  -3.9 -19.1  13.9 -13.2  20.0               4
both|trail_3atr|market|standard             24.4    4.8 -30.6 -31.1   1.5 -40.3   2.9               4
trend_htf|trail_3atr|limit|standard          7.5   14.1 -21.3 -13.9  -0.3 -19.0  12.8               3
vol_breakout|fixed_3R|limit|aggressive     214.2   37.2 -55.5 -70.2 -11.0  19.7 -48.3               3
vol_breakout|fixed_3R|limit|standard        50.8   26.1 -18.2 -36.9  21.4  -1.9   0.0               3
vol_breakout|fixed_3R|market|standard       30.7   49.1 -16.7 -43.1 -16.0 -26.3   0.6               3
vol_breakout|trail_3atr|market|standard     15.5    2.7  -5.4 -27.2  -0.8 -21.6   3.4               3
vol_breakout|trail_2atr|limit|standard      27.3   -0.9 -14.2 -18.6   1.3 -30.9   4.2               3
vol_breakout|trail_3atr|limit|aggressive    62.3   -1.3 -22.8 -58.9  37.2 -31.7  58.7               3
both|fixed_3R|market|standard               26.1   35.9 -40.0 -57.3 -22.1 -47.2   1.9               3
both|fixed_3R|limit|standard                42.5   62.0 -40.8 -48.0  -9.9 -27.3  -9.3               2
vol_breakout|trail_2atr|limit|aggressive    78.4   -9.6 -43.0 -57.8  -3.4 -61.4   8.2               2
vol_breakout|fixed_3R|market|aggressive     76.3  204.9 -54.6 -83.6 -51.1 -65.7 -20.0               2
trend_htf|trail_3atr|market|standard         5.9    8.4 -27.5 -25.6 -15.5 -39.0  -2.4               2
vol_breakout|trail_3atr|market|aggressive   34.1   -1.7 -31.1 -64.5  -8.9 -50.6   0.1               2
trend_htf|trail_3atr|limit|aggressive       13.1   50.3 -60.4 -45.9 -14.3 -40.0  -5.9               2
both|fixed_3R|limit|aggressive              59.6  126.5 -69.6 -83.8 -74.4 -80.2 -47.9               2
trend_htf|trail_2atr|limit|standard         16.4   21.6 -36.2 -45.4  -3.1 -43.4 -13.6               2
both|fixed_3R|market|aggressive            -27.8   81.8 -71.4 -88.6 -53.3 -90.2   4.3               2
both|trail_2atr|limit|standard              43.7    6.8 -54.2 -53.1 -11.6 -55.3  -9.9               2
trend_htf|trail_2atr|market|standard       -16.4   11.5 -33.4 -54.6 -34.4 -54.7 -20.8               1
both|trail_2atr|limit|aggressive            78.0  -35.3 -86.3 -87.7 -25.4 -91.4 -17.8               1
vol_breakout|trail_2atr|market|standard      7.4   -4.7 -20.6 -31.0 -27.4 -28.8 -15.1               1
vol_breakout|trail_2atr|market|aggressive    7.8  -20.3 -49.7 -68.2 -54.8 -71.8 -38.8               1
both|trail_3atr|market|aggressive           24.7  -10.4 -73.4 -80.6 -52.0 -74.6 -40.0               1
trend_htf|fixed_3R|limit|aggressive        -44.6    2.0 -72.1 -79.2 -53.5 -70.4 -22.5               1
trend_htf|fixed_3R|market|standard         -23.7   -7.9   0.3 -50.3 -15.2 -40.1  -6.2               1
trend_htf|trail_3atr|market|aggressive     -17.6   23.4 -68.5 -68.8 -36.3 -74.9  -4.9               1
trend_htf|trail_2atr|limit|aggressive      -22.8   44.5 -67.1 -78.6 -25.7 -81.4 -27.4               1
trend_htf|trail_2atr|market|aggressive     -35.8   45.7 -84.5 -93.8 -70.6 -93.9 -82.3               1
both|trail_2atr|market|standard            -27.5   -8.1 -54.5 -64.6 -40.8 -57.8 -30.6               0
both|trail_2atr|market|aggressive           -4.0  -11.7 -88.5 -95.7 -70.1 -95.5 -76.8               0
trend_htf|fixed_3R|limit|standard           -8.4   -0.2 -31.5 -38.4  -7.5 -14.6  -8.8               0
trend_htf|fixed_3R|market|aggressive       -40.8  -20.3 -67.7 -83.9 -70.1 -89.3 -11.5               0
```

## Walk-forward (each year trade the config that had done best in all previous years)

```
year                                picked  prior_growth_x  return_pct  max_drawdown_pct  trades  btc_hold_pct
2021  vol_breakout|fixed_3R|limit|standard            1.51        26.1             -26.2     224          59.5
2022          both|fixed_3R|limit|standard            2.31       -40.8             -47.6     367         -64.2
2023 vol_breakout|fixed_3R|market|standard            1.62       -43.1             -55.2     254         155.6
2024  vol_breakout|fixed_3R|limit|standard            0.98        21.4             -15.1     231         120.9
2025  vol_breakout|fixed_3R|limit|standard            1.19        -1.9             -30.6     235          -6.4
2026  vol_breakout|fixed_3R|limit|standard            1.17         0.0             -16.1     220         -49.4
```
