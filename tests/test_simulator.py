from datetime import datetime, timezone

import pytest

from crypto_desk.simulator import Account, PaperExchange, liquidation_price, round_qty


def sim():
    return PaperExchange(maker_fee=0.0002, taker_fee=0.0006, slippage_bps=0, funding_hours=(0, 8, 16))


def test_liquidation_price_isolated():
    assert liquidation_price("long", 100, 2, 0.004) == pytest.approx(50.4)
    assert liquidation_price("short", 100, 2, 0.004) == pytest.approx(149.6)
    assert liquidation_price("long", 100, 10, 0.004) == pytest.approx(90.4)


def test_round_qty_to_contracts():
    assert round_qty(0.00459, 0.001) == 0.004
    assert round_qty(0.0009, 0.001) == 0.0


def test_open_charges_taker_fee_and_locks_margin():
    a, s = Account("t", 200), sim()
    p = s.open(a, "X", "long", 1.0, 2, stop=90, target=120, bid=99.9, ask=100, mmr=0.004, ts=0)
    assert p.entry == 100 and p.entry_fee == pytest.approx(0.06)
    assert p.margin == 50 and a.balance == pytest.approx(199.94) and a.free() == pytest.approx(149.94)


def test_slippage_against_you():
    a = Account("t", 1000)
    s = PaperExchange(slippage_bps=10)
    long = s.open(a, "X", "long", 1, 2, 90, None, bid=99, ask=100, mmr=0.004, ts=0)
    short = s.open(a, "Y", "short", 1, 2, 110, None, bid=99, ask=100, mmr=0.004, ts=0)
    assert long.entry == pytest.approx(100.1) and short.entry == pytest.approx(98.901)


def test_insufficient_margin_rejected():
    a = Account("t", 10)
    with pytest.raises(ValueError):
        sim().open(a, "X", "long", 1, 2, 90, None, 99.9, 100, 0.004, 0)


def test_stop_fill_and_pnl():
    a, s = Account("t", 200), sim()
    s.open(a, "X", "long", 1.0, 2, stop=95, target=110, bid=100, ask=100, mmr=0.004, ts=0)
    fills = s.on_candle(a, "X", 99, 99.5, 94, 96, ts=60_000)
    f = fills[0]
    assert f.reason == "stop" and f.exit_price == 95
    assert f.net_pnl == pytest.approx(-5 - 0.06 - 95 * 0.0006)
    assert a.balance == pytest.approx(200 + f.net_pnl) and not a.positions


def test_gap_through_stop_fills_at_open():
    a, s = Account("t", 200), sim()
    s.open(a, "X", "long", 1.0, 2, stop=95, target=None, bid=100, ask=100, mmr=0.004, ts=0)
    f = s.on_candle(a, "X", 93, 94, 92, 93, ts=60_000)[0]
    assert f.exit_price == 93


def test_target_uses_maker_fee_and_stop_wins_ties():
    a, s = Account("t", 200), sim()
    s.open(a, "X", "short", 1.0, 2, stop=105, target=90, bid=100, ask=100, mmr=0.004, ts=0)
    f = s.on_candle(a, "X", 99, 99, 89, 90, ts=60_000)[0]
    assert f.reason == "target" and f.exit_fee == pytest.approx(90 * 0.0002) and f.gross_pnl == pytest.approx(10)
    s.open(a, "X", "long", 1.0, 2, stop=95, target=105, bid=100, ask=100, mmr=0.004, ts=0)
    assert s.on_candle(a, "X", 100, 106, 94, 100, ts=60_000)[0].reason == "stop"


def test_liquidation_loses_margin_only():
    a, s = Account("t", 200), sim()
    p = s.open(a, "X", "long", 1.0, 10, stop=80, target=None, bid=100, ask=100, mmr=0.004, ts=0)
    f = s.on_candle(a, "X", 95, 95, 85, 86, ts=60_000)[0]
    assert f.reason == "liquidation" and f.gross_pnl == pytest.approx(-p.margin)
    assert a.balance == pytest.approx(200 - 0.06 - 10)


def test_candles_before_entry_ignored():
    a, s = Account("t", 200), sim()
    s.open(a, "X", "long", 1.0, 2, stop=95, target=None, bid=100, ask=100, mmr=0.004, ts=120_000)
    assert s.on_candle(a, "X", 99, 99, 90, 96, ts=60_000) == []


def test_funding_once_per_window_and_direction():
    a, s = Account("t", 1000), sim()
    s.open(a, "X", "long", 1.0, 2, 90, None, 100, 100, 0.004, ts=0)
    s.open(a, "Y", "short", 1.0, 2, 110, None, 100, 100, 0.004, ts=0)
    t = datetime(2026, 12, 6, 8, 0, 30, tzinfo=timezone.utc)
    bal = a.balance
    assert s.apply_funding(a, "X", 0.001, 100, t) == pytest.approx(0.1)
    assert s.apply_funding(a, "X", 0.001, 100, t.replace(minute=5)) == 0
    assert s.apply_funding(a, "Y", 0.001, 100, t) == pytest.approx(-0.1)
    assert a.balance == pytest.approx(bal)
    assert s.apply_funding(a, "X", 0.001, 100, t.replace(hour=9)) == 0


def test_funding_skips_positions_opened_after_funding_time():
    a, s = Account("t", 1000), sim()
    t = datetime(2026, 12, 6, 8, 30, tzinfo=timezone.utc)
    s.open(a, "X", "long", 1.0, 2, 90, None, 100, 100, 0.004, ts=int(t.timestamp() * 1000))
    assert s.apply_funding(a, "X", 0.001, 100, t) == 0


def test_flatten_and_equity():
    a, s = Account("t", 200), sim()
    s.open(a, "X", "long", 1.0, 2, 90, None, 100, 100, 0.004, ts=0)
    assert a.equity({"X": 110}) == pytest.approx(200 - 0.06 + 10)
    f = s.flatten(a, None, bid=110, ask=110.1, ts=1)
    assert f[0].reason == "flatten" and not a.positions


def test_trailing_stop_ratchets_and_never_loosens():
    a, s = Account("t", 1000), sim()
    p = s.open(a, "X", "long", 1.0, 2, stop=94, target=None, bid=100, ask=100, mmr=0.004, ts=0,
               trail_mult=2, trail_atr=3)
    s.on_candle(a, "X", 100, 110, 99, 109, ts=60_000)
    assert p.stop == 104                      # 110 - 2*3
    s.on_candle(a, "X", 109, 109, 105, 106, ts=120_000)
    assert p.stop == 104                      # pullback doesn't loosen it
    f = s.on_candle(a, "X", 106, 106, 103, 103, ts=180_000)[0]
    assert f.reason == "stop" and f.exit_price == 104 and f.gross_pnl == 4


def test_trailing_stop_moves_after_the_candle_check():
    # the same candle's high must not tighten the stop before its low is checked
    a, s = Account("t", 1000), sim()
    s.open(a, "X", "long", 1.0, 2, stop=94, target=None, bid=100, ask=100, mmr=0.004, ts=0, trail_mult=1, trail_atr=1)
    assert s.on_candle(a, "X", 100, 120, 95, 118, ts=60_000) == []


def test_short_trailing():
    a, s = Account("t", 1000), sim()
    p = s.open(a, "X", "short", 1.0, 2, stop=106, target=None, bid=100, ask=100, mmr=0.004, ts=0,
               trail_mult=2, trail_atr=3)
    s.on_candle(a, "X", 100, 101, 90, 91, ts=60_000)
    assert p.stop == 96


def test_limit_fills_only_through_and_pays_maker():
    a, s = Account("t", 1000), sim()
    s.place_limit(a, "X", "long", 1.0, 2, price=99, stop=95, target=None, mmr=0.004, ts=0, expiry_h=1)
    s.on_candle(a, "X", 100, 101, 99, 100, ts=0)          # touches 99, doesn't trade through
    assert not a.positions and a.orders
    s.on_candle(a, "X", 100, 100, 98.5, 99.5, ts=60_000)
    assert a.positions and not a.orders
    p = a.positions[0]
    assert p.entry == 99 and p.entry_fee == pytest.approx(99 * 0.0002)
    assert s.filled and s.filled[0][1] is p


def test_limit_gap_fills_at_open_and_expires():
    a, s = Account("t", 1000), sim()
    s.place_limit(a, "X", "long", 1.0, 2, price=99, stop=90, target=None, mmr=0.004, ts=0, expiry_h=1)
    s.on_candle(a, "X", 97, 98, 96, 97, ts=60_000)
    assert a.positions[0].entry == 97
    b = Account("u", 1000)
    s.place_limit(b, "X", "long", 1.0, 2, price=99, stop=90, target=None, mmr=0.004, ts=0, expiry_h=1)
    s.on_candle(b, "X", 100, 101, 100, 100, ts=3_600_000)
    assert not b.orders and not b.positions and s.cancelled[-1][1] == "expired"


def test_limit_filled_then_stopped_same_candle():
    a, s = Account("t", 1000), sim()
    s.place_limit(a, "X", "long", 1.0, 2, price=99, stop=97, target=None, mmr=0.004, ts=0, expiry_h=1)
    f = s.on_candle(a, "X", 100, 100, 96, 98, ts=60_000)
    assert f and f[0].reason == "stop"


def test_partial_take_profit_then_breakeven():
    a, s = Account("t", 1000), sim()
    p = s.open(a, "X", "long", 2.0, 5, stop=95, target=None, bid=100, ask=100, mmr=0.004, ts=0, tp1=107.5, tp1_frac=0.5)
    s.on_candle(a, "X", 100, 108, 99, 107, ts=60_000)
    assert p.qty == pytest.approx(1.0) and p.stop == 100 and p.partial_pnl == pytest.approx(7.5 - 107.5 * 0.0002)
    f = s.on_candle(a, "X", 106, 106, 99, 100, ts=120_000)[0]          # remaining half stopped at breakeven
    assert f.reason == "stop" and f.exit_price == 100
    assert f.net_pnl == pytest.approx(7.5 - 107.5 * 0.0002 - p.entry_fee - 100 * 0.0006)
    assert a.balance == pytest.approx(1000 + f.net_pnl)
