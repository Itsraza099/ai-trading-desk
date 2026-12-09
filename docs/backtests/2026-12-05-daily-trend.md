# Daily trend-following backtest

2020-07-01 to 2026-12-04, start 200 USD, BTC+ETH 50/50, Hyperliquid costs, no AI.
Variants were fixed before any results (see daily_trend.py docstring).

## Whole period
```
                   variant  total_return_pct  cagr_pct  max_drawdown_pct  return_per_drawdown  trades_per_year  fees  funding  skipped_below_min
          sma100|long_flat             251.7      21.6             -30.6                 0.71             15.3 21.18   107.89                0.0
    sma100|long_flat_short             627.3      36.2             -38.6                 0.94             30.5 45.31    78.18                0.0
          sma200|long_flat             174.5      17.0             -17.3                 0.98              7.0  6.76    52.16                0.0
    sma200|long_flat_short             311.7      24.6             -29.3                 0.84             14.0 13.65    42.14                0.0
      donchian20|long_flat              57.0       7.3             -45.0                 0.16             13.1 13.80   145.75                0.0
donchian20|long_flat_short              77.0       9.3             -73.5                 0.13             22.4 18.59   106.23                0.0
      donchian50|long_flat              67.7       8.4             -30.8                 0.27              8.4  6.18    96.35                0.0
donchian50|long_flat_short             164.0      16.3             -58.8                 0.28             12.9 10.05    84.01                0.0
                  hold_BTC             392.5      28.2             -76.7                 0.37              0.2   NaN      NaN                NaN
                  hold_ETH             512.0      32.6             -79.4                 0.41              0.2   NaN      NaN                NaN
                hold_50_50             452.7      30.5             -77.4                 0.39              0.2   NaN      NaN                NaN
```

## Return % by year
```
                             2020   2021  2022   2023   2024  2025   2026
sma100|long_flat             90.6    4.4 -21.4   96.7    3.4  -4.8   16.0
sma100|long_flat_short       72.4   -2.3  23.7   60.3  -14.4  20.1  111.6
sma200|long_flat             29.7    1.2  -1.6   48.7   20.4   4.6   13.4
sma200|long_flat_short       29.7  -18.5  34.3   41.1   15.5  14.9   54.9
donchian20|long_flat         87.0   23.5 -29.8   28.5    1.2 -16.6  -10.7
donchian20|long_flat_short   78.4    2.4  -4.0  -22.1   -6.6 -31.8  103.4
donchian50|long_flat         41.8    5.3 -15.5   18.1    6.8   4.9    0.4
donchian50|long_flat_short   41.8   13.0  -3.4  -12.6   -8.0  26.1   68.2
hold_BTC                    213.6   59.6 -64.2  155.9  121.1  -6.4  -48.1
hold_ETH                    219.1  398.7 -67.5   90.9   46.1 -11.0  -52.4
hold_50_50                  216.3  231.8 -66.7  107.5   69.6  -9.1  -50.6
```

## Walk-forward (pick by best return-per-drawdown over all prior years)
```
year                 picked  prior_return_per_dd  return_pct  hold_BTC_pct  hold_50_50_pct
2021       sma100|long_flat                15.87         4.4          59.6           231.8
2022   donchian20|long_flat                 3.40       -29.8         -64.2           -66.7
2023 sma100|long_flat_short                 1.26        60.3         155.9           107.5
2024       sma200|long_flat                 1.29        20.4         121.1            69.6
2025       sma200|long_flat                 1.18         4.6          -6.4            -9.1
2026       sma200|long_flat                 1.01        13.4         -48.1           -50.6
```

Walk-forward chained: {'total_return_pct': np.float64(67.9), 'cagr_pct': np.float64(9.1), 'max_drawdown_pct': -40.0, 'return_per_drawdown': np.float64(0.23), 'trades_per_year': 0.0}
Holding over the same walk-forward years: {'hold_BTC': {'total_return_pct': 55.0, 'cagr_pct': 7.7, 'max_drawdown_pct': -76.7, 'return_per_drawdown': 0.1, 'trades_per_year': 0.0}, 'hold_ETH': {'total_return_pct': 93.8, 'cagr_pct': 11.8, 'max_drawdown_pct': -79.4, 'return_per_drawdown': 0.15, 'trades_per_year': 0.0}, 'hold_50_50': {'total_return_pct': 74.5, 'cagr_pct': 9.9, 'max_drawdown_pct': -77.4, 'return_per_drawdown': 0.13, 'trades_per_year': 0.0}}
