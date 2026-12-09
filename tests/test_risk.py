from datetime import datetime, timedelta, timezone

import pytest

from crypto_desk.config import load_config
from crypto_desk.risk import RiskManager, TradePlan
from crypto_desk.simulator import Account, PaperExchange

NOW = datetime(2026, 12, 7, 12, 0, tzinfo=timezone.utc)


def rm(name="standard", slip=0):
    return RiskManager(load_config().risk_profile(name), taker_fee=0.0006, slippage_bps=slip)


def acct(bal=200.0):
    a = Account("t", bal, peak_equity=bal)
    a.day_start_equity = a.week_start_equity = bal
    return a


def ev(r, plan, a, bid=100.0, ask=100.0, cs=0.001, events=()):
    return r.evaluate(plan, a, a.equity({}), bid, ask, cs, 0.004, 125, NOW, list(events))


def test_profiles_match_brief():
    s, g = load_config().risk_profile("standard"), load_config().risk_profile("aggressive")
    assert (s.risk_per_trade, s.leverage, s.max_leverage, s.max_positions) == (0.01, 2, 5, 2)
    assert (s.daily_loss_stop, s.weekly_loss_pause, s.kill_switch_drawdown, s.news_blackout_minutes) == (0.03, 0.08, 0.15, 15)
    assert (g.risk_per_trade, g.max_leverage, g.daily_loss_stop, g.kill_switch_drawdown) == (0.03, 10, 0.08, 0.35)


def test_size_is_equity_times_risk_over_stop_distance():
    d = ev(rm(), TradePlan("X", "long", stop=98, target=104), acct())
    assert d.approved, d.reasons
    # 200 * 1% = 2 USDT risk; stop distance 2 plus fees ~0.12 -> ~0.943 units, floored to 0.001
    assert d.qty == pytest.approx(0.943, abs=0.001)
    assert d.risk_usd <= 2.0 and d.leverage == 2


def test_stop_required_and_side():
    r = rm()
    assert not ev(r, TradePlan("X", "long", stop=None, target=110), acct()).approved
    d = ev(r, TradePlan("X", "long", stop=101, target=110), acct())
    assert not d.approved and "stop" in d.reasons[0]


def test_reward_risk_minimum():
    d = ev(rm(), TradePlan("X", "long", stop=98, target=101), acct())
    assert not d.approved and any("reward:risk" in x for x in d.reasons)


def test_stop_must_be_well_before_liquidation_steps_leverage_down():
    # aggressive 10x: liq ~ 90.4; stop at 93 is 73% of the way -> leverage stepped down until it fits
    d = ev(rm("aggressive"), TradePlan("X", "long", stop=93, target=115), acct(1000))
    assert d.approved and d.leverage < 10
    assert abs(100 - 93) <= 0.5 * abs(100 - d.liq)


def test_leverage_capped_by_profile_max():
    r = rm("standard")
    assert ev(r, TradePlan("X", "long", stop=99, target=103), acct()).leverage <= 5


def test_max_positions_and_one_per_symbol():
    r, a, s = rm(), acct(10_000), PaperExchange(slippage_bps=0)
    s.open(a, "X", "long", 1, 2, 90, None, 100, 100, 0.004, 0)
    assert not ev(r, TradePlan("X", "long", 98, 104), a).approved
    s.open(a, "Y", "long", 1, 2, 90, None, 100, 100, 0.004, 0)
    d = ev(r, TradePlan("Z", "long", 98, 104), a)
    assert not d.approved and any("positions" in x for x in d.reasons)


def test_daily_and_weekly_limits():
    r, a = rm(), acct()
    a.day_start_equity = 207  # equity 200 is -3.4% on the day
    assert not ev(r, TradePlan("X", "long", 98, 104), a).approved
    a.day_start_equity, a.week_start_equity = 200, 218  # -8.3% on the week
    d = ev(r, TradePlan("X", "long", 98, 104), a)
    assert not d.approved and any("weekly" in x for x in d.reasons)


def test_kill_switch_trips_and_blocks():
    r, a = rm(), acct()
    a.peak_equity = 240
    assert r.update_state(a, 200, NOW) == ["kill_switch"] and a.halted
    assert not ev(r, TradePlan("X", "long", 98, 104), a).approved
    assert r.update_state(a, 199, NOW) == []  # trips once


def test_state_rolls_day_and_week():
    r, a = rm(), Account("t", 200)
    r.update_state(a, 200, NOW)
    assert a.day_start_equity == 200 and a.week_start_equity == 200
    r.update_state(a, 190, NOW + timedelta(days=1))
    assert a.day_start_equity == 190 and a.week_start_equity == 200


def test_news_blackout_window():
    r = rm()
    events = [("CPI", NOW + timedelta(minutes=10))]
    assert not ev(r, TradePlan("X", "long", 98, 104), acct(), events=events).approved
    assert ev(r, TradePlan("X", "long", 98, 104), acct(), events=[("CPI", NOW + timedelta(minutes=20))]).approved


def test_too_small_for_one_contract():
    # 1% of 200 = 2 USDT; a 2000-wide stop on BTC with 0.001 contracts can't be sized
    d = ev(rm(), TradePlan("X", "long", stop=41000, target=49000), acct(), bid=43000, ask=43000)
    assert not d.approved and any("one contract" in x for x in d.reasons)


def test_shrinks_to_fit_free_margin():
    d = ev(rm(), TradePlan("X", "long", stop=99.9, target=100.5), acct(), )
    assert d.approved and d.checks.get("shrunk_to_fit_margin")
    assert d.qty * d.est_entry / d.leverage <= 200


def test_min_notional_and_limit_entry_pricing():
    r = RiskManager(load_config().risk_profile("standard"), taker_fee=0.00045, slippage_bps=0, maker_fee=0.00015,
                    min_notional=10)
    a = acct(200)
    # tiny position: 1% of 200 = 2 USD risk on a 50% stop -> ~4 USD notional < $10 minimum
    d = ev(r, TradePlan("X", "long", stop=50, target=200), a, cs=0.00001)
    assert not d.approved and any("minimum" in x for x in d.reasons)
    d = ev(r, TradePlan("X", "long", stop=95, target=None, limit_price=98), a, cs=0.00001)
    assert d.approved and d.est_entry == 98


def test_pending_orders_count_toward_limits():
    from crypto_desk.simulator import PaperExchange
    r, a, s = rm(), acct(10_000), PaperExchange(slippage_bps=0)
    s.place_limit(a, "X", "long", 1, 2, 99, 90, None, 0.004, 0, 3)
    assert not ev(r, TradePlan("X", "long", 98, 104), a).approved
