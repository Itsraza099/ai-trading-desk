# Pre-registration: (1) 4h breakout on more coins, (2) funding carry

Written and committed 8 Dec 2026, before any data for these coins or any carry result was looked at.
the owner: "sure add it". Paper only. Anything that passes (1) may be added to the three intraday paper accounts;
(2) becomes a new paper account only if it clearly works, and only after telling the owner first.

## (1) Coin expansion of the 4h breakout (id_donchian4h)
**Coins** (fixed now): the most-traded Hyperliquid perps (24h volume on 8 Dec 2026) that have Binance USD-M
history from before 2021-01, so there are at least ~2 in-sample years after the 200-day warm-up:
ZEC, NEAR, XRP, XMR, AAVE, ADA, BNB, DOGE, UNI, LINK. Too new to test: HYPE, ENA, STRK, SUI and other post-2023 listings.
If Binance's history for a coin stops before 2026 (e.g. delisted), it is reported as untestable, not replaced.

**Rule**: exactly the live rule, no re-tuning per coin: 4h close beyond the prior 55-bar high/low, trend filter
on (4h EMA20 vs EMA50 and daily close vs 200-day SMA), signal once per 4h close, limit entry 0.1 x 15m ATR better,
1h expiry, stop 2 x 4h ATR, 50% off at 1.5R then breakeven, trail 2 x 1h ATR, 72h max hold. Engine: setup_lab.
**Costs**: Hyperliquid fees and Binance funding as before; slippage raised to 5 bps + 2 bps half-spread for these
thinner coins (BTC/ETH/SOL stay at 3 + 0.5).

**Pass per coin** (all required): >= 60 trades over the whole period; average R > 0 in BOTH the in-sample
(start to 2023-12-31) and out-of-sample (2024-01-01 to 2026-12-07) periods; whole-period profit factor >= 1.10.
With 10 coins and a coin-flip chance of ~25% to be positive in both periods by luck, 2-3 lucky passes are possible;
the portfolio test below is the real check.

**Portfolio**: BTC, ETH, SOL plus the passing coins, whole period and out-of-sample, at
- 1% risk: (a) today's cap of 2 open positions; (b) 1 per coin, up to 4 open (max 4% at risk)
- 3% risk / 10x: (a) 2 open; (b) 1 per coin, up to 3 open (max 9% at risk)
with the -3% daily stop on new entries and the kill switch (-15% / -35%). Also reported: trades a week, average
pairwise correlation of the coins' daily returns, and of the setup's daily R across coins.

## (2) Funding carry (cash-and-carry), paper
**Idea**: hold the coin spot and short the same amount of the Hyperliquid perp, so price moves cancel and the
position collects funding when funding is positive.

**Coins**: BTC, ETH, SOL, XRP, DOGE (spot available on UK-registered exchanges).
**Data**: Binance spot and perp 1h closes (the basis = perp vs spot price difference), Binance 8h funding history
(from 2019/2020) and Hyperliquid hourly funding history where it exists; Hyperliquid funding is used as the income
whenever available, Binance funding before that. The signal uses the same series as the income.

**Rules** (decided daily at 00:00 UTC): signal = trailing 7-day average funding, annualised.
Enter (long spot + short perp, equal size) when signal > E; exit when signal < X.
Grid: E in {10%, 20%} a year, X in {0%, 5%} a year: 4 variants per coin. Baseline: always on (no timing).
**Costs**: spot leg 0.25% per side (UK retail exchange, maker-ish tier), perp leg Hyperliquid taker 0.045% per side,
slippage 3 bps per leg. Basis risk: P/L includes the change in perp-minus-spot price over the hold.
**Capital**: per $1 of hedge, $1 in spot plus $0.50 perp margin (2x on the short): returns are on $1.50.
Reported: how often a 2x short would have needed a top-up (price up > 40% from entry within one position).

**Judgement**: tune on 2020-07 to 2023-12, pick the best variant per coin, judge on 2024-01 to 2026-12.
"Clearly works" (all required): out-of-sample annualised return on capital >= 5% after costs, worst drawdown
better than -10%, positive in each of 2024, 2025 and 2026, and better than the always-on baseline.

**Perp-only variant** (reported, not a candidate): short Hyperliquid perp, long Binance perp when the 7-day
average funding spread (HL minus Binance) > 10% a year, exit < 2%; from the start of Hyperliquid funding data.
Flagged: Binance/Bybit derivatives aren't available to UK retail users, so this is information only.

**Honest constraints stated in the report**: capital is split across two venues (no cross-margin); a rally means
topping up the short; UK FCA rules restrict crypto derivatives for retail customers and how Hyperliquid fits
that is unclear (not legal advice); funding is often near the 11%-a-year baseline and can turn negative.

## Addendum (8 Dec 2026, 22:58, before any cross-venue result): futures only
the owner: "No spot only futures". The spot + perp carry above is dropped as a candidate (its results stay in the repo as
information). Replaced by a **cross-venue perp funding spread**, futures only:
- Venues: Hyperliquid vs each of Binance, Bybit, OKX (USDT perps), coins BTC, ETH, SOL, XRP, DOGE.
- Signal: trailing 7-day average of (Hyperliquid funding - other venue funding), annualised, checked daily 00:00 UTC.
  Enter when |signal| > E: short the perp on the venue with the HIGHER funding, long the same size on the other.
  Exit when |signal| < X or the sign flips. Grid: E in {10%, 20%} a year, X in {2%, 5%}.
- Costs: taker fees per side Hyperliquid 0.045%, Binance 0.05%, Bybit 0.055%, OKX 0.05%, plus 3 bps slippage per
  leg per side. Capital: $0.50 margin on each venue per $1 hedged (2x each leg) = $1.00 capital per $1 hedged.
  The legs are resized to capital when they drift > 25% (fees paid). Price difference between the two venues'
  perps is not modelled (both track the same index; long venue price history isn't available) - stated as a limit.
  Top-up events counted: price moving > 40% against either leg within one position.
- Periods (Hyperliquid funding starts May/Jun 2023): tune 2023-06-01 to 2024-12-31, judge 2025-01-01 to 2026-12-07.
- Pass: out-of-sample >= 5% a year on capital, worst drawdown better than -5%, positive in both 2025 and 2026.
- Directional single-venue funding extremes were already tested (setup lab, "funding_fade"): lost money
  out-of-sample on BTC, SOL and ETH. Not re-run.
- Flag: UK retail users generally can't open Binance, Bybit or OKX derivatives accounts, so the second leg may not be
  usable in real life; this is a paper test.
