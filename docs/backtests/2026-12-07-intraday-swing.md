# Intraday swing backtest (pre-registered setups)

2020-07-01 to 2026-12-07. hyperliquid fees/rules, Binance prices, start 200 USD, decisions every 15m, no AI.

Buy & hold BTC: +430.7% (max drawdown -77.3%). By year: 2020 bull +216% | 2021 bull +60% | 2022 bear -64% | 2023 bull +156% | 2024 bull +121% | 2025 sideways -6% | 2026 bear -45%

## Whole period
```
                                    config  trades  trades_per_week  win_rate  avg_R  profit_factor  return_pct  max_drawdown_pct   fees  funding  limit_fill_rate  kill_switch_hits
          id_flush|limit|intraday_standard     648             1.93      39.5  0.038           0.90       -23.5             -42.8  51.07     6.26             95.7                 4
   id_failed_break|limit|intraday_standard    1055             3.14      36.4 -0.042           0.85       -56.7             -61.5  74.89    10.18             95.1                10
         id_flush|market|intraday_standard     650             1.94      36.3 -0.126           0.69       -57.7             -61.9  55.56     4.99              NaN                 6
     id_asia_break|limit|intraday_standard    1309             3.90      35.0 -0.062           0.82       -69.4             -76.7  71.47     9.01             94.1                12
        id_flush|limit|intraday_aggressive     615             1.83      38.9  0.028           0.79       -71.4             -84.5  67.44    11.18             93.5                 6
    id_asia_break|market|intraday_standard    1393             4.15      35.6 -0.092           0.80       -74.4             -78.3 101.01     9.15              NaN                13
  id_failed_break|market|intraday_standard    1098             3.27      36.0 -0.125           0.76       -75.8             -78.2  88.04     9.05              NaN                12
 id_failed_break|limit|intraday_aggressive    1046             3.12      36.8 -0.035           0.86       -92.1             -94.4 116.97    22.98             95.1                11
       id_flush|market|intraday_aggressive     638             1.90      36.7 -0.120           0.63       -92.7             -94.6  65.17     9.06              NaN                 8
   id_asia_break|limit|intraday_aggressive    1233             3.67      34.9 -0.062           0.84       -97.8             -98.6 100.26    21.29             93.3                13
  id_asia_break|market|intraday_aggressive    1183             3.52      35.7 -0.100           0.82       -98.3             -98.8 128.36    19.97              NaN                12
         all_four|market|intraday_standard    2573             7.66      36.2 -0.169           0.77       -99.0             -99.0 121.21    20.16              NaN                43
          all_four|limit|intraday_standard    2893             8.62      35.8 -0.098           0.81       -99.0             -99.0 111.12    23.94             92.5                47
       id_pullback|limit|intraday_standard    3304             9.84      37.9 -0.072           0.82       -99.0             -99.0 117.99    23.45             92.7                50
id_failed_break|market|intraday_aggressive     949             2.83      35.7 -0.151           0.79       -99.0             -99.2 112.02    18.22              NaN                13
      id_pullback|market|intraday_standard    2399             7.14      36.1 -0.182           0.76       -99.0             -99.0 121.13    19.06              NaN                41
     id_pullback|limit|intraday_aggressive    1219             3.63      35.9 -0.055           0.87       -99.5             -99.6 154.60    48.07             90.8                21
    id_pullback|market|intraday_aggressive     988             2.94      37.1 -0.151           0.78       -99.5             -99.6 138.75    24.47              NaN                18
        all_four|limit|intraday_aggressive    1207             3.59      36.0 -0.057           0.86       -99.5             -99.7 157.69    43.59             90.5                22
       all_four|market|intraday_aggressive     882             2.63      36.4 -0.178           0.71       -99.5             -99.5 108.66    19.14              NaN                17
```

## Return % by year (fresh start each year)
```
year                                        2020  2021  2022  2023  2024  2025  2026  years_positive
config                                                                                              
id_flush|limit|intraday_standard           -16.5 -12.0  -8.8  -3.3  -0.3   4.4   8.6               2
id_flush|limit|intraday_aggressive         -47.2 -27.6 -26.6 -17.8  -3.7  10.7  17.0               2
id_asia_break|limit|intraday_standard       -3.5  -9.8 -22.3 -11.4 -34.7 -20.4   9.9               1
id_flush|market|intraday_standard          -19.9 -13.8 -17.7 -23.5  -5.6  -3.2   5.9               1
id_flush|market|intraday_aggressive        -46.7 -40.2 -43.2 -50.5 -18.3 -10.4  15.7               1
all_four|limit|intraday_aggressive         -62.2 -98.2 -94.2 -98.9 -96.4 -98.4 -63.1               0
id_failed_break|market|intraday_standard   -14.6 -14.1 -10.7 -30.0 -30.5 -19.2 -15.5               0
id_pullback|market|intraday_aggressive     -78.9 -99.0 -95.8 -99.5 -99.0 -99.5 -94.1               0
id_pullback|limit|intraday_standard        -30.1 -76.1 -46.0 -83.5 -69.7 -67.6 -56.3               0
id_pullback|limit|intraday_aggressive      -51.8 -98.9 -91.9 -98.9 -97.2 -97.1 -82.7               0
id_failed_break|market|intraday_aggressive -35.9 -38.8 -31.0 -71.3 -67.8 -50.6 -40.4               0
all_four|limit|intraday_standard           -27.1 -72.5 -54.3 -78.7 -59.2 -70.8 -40.4               0
id_failed_break|limit|intraday_standard     -8.6  -6.6  -3.0 -21.7 -17.5  -9.3  -6.8               0
id_failed_break|limit|intraday_aggressive  -28.3 -26.6 -14.5 -51.4 -49.2 -23.5 -20.1               0
id_asia_break|market|intraday_standard      -6.1 -10.2 -23.6 -19.8 -36.5 -20.0  -2.0               0
id_asia_break|market|intraday_aggressive   -20.5 -25.9 -56.3 -57.3 -75.9 -47.8  -7.2               0
id_asia_break|limit|intraday_aggressive    -11.9 -27.4 -61.5 -44.4 -66.7 -54.6  -1.2               0
all_four|market|intraday_standard          -42.8 -76.8 -66.0 -89.5 -82.1 -85.1 -62.2               0
all_four|market|intraday_aggressive        -84.6 -99.0 -95.2 -99.5 -98.3 -99.4 -86.4               0
id_pullback|market|intraday_standard       -42.5 -78.7 -68.6 -88.3 -82.7 -85.4 -54.7               0
```

## Walk-forward (each year: the config with the best record in all previous years)
```
year                                  picked  prior_growth_x  return_pct  max_drawdown_pct  trades  btc_hold_pct
2021   id_asia_break|limit|intraday_standard            0.96        -9.8             -14.7     187          59.5
2022   id_asia_break|limit|intraday_standard            0.87       -22.3             -26.3     193         -64.2
2023 id_failed_break|limit|intraday_standard            0.83       -21.7             -21.7     161         155.6
2024 id_failed_break|limit|intraday_standard            0.65       -17.5             -23.4     205         120.9
2025        id_flush|limit|intraday_standard            0.65         4.4              -6.6      55          -6.4
2026        id_flush|limit|intraday_standard            0.67         8.6             -12.5      58         -44.6
```
