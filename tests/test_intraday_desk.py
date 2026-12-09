import numpy as np
import pandas as pd
import pytest

from crypto_desk.alerts import Alerter
from crypto_desk.daily_desk import AIBundle
from crypto_desk.feed import TF_MS, Snapshot, ohlcv_frame
from crypto_desk.intraday_desk import IntradayDesk
from crypto_desk.journal import Journal
from crypto_desk.ai.memory import Memory
from crypto_desk.scanner import Setup, compute_features
from conftest import SPEC, make_candles

T0 = 1_796_472_000_000            # 2026-12-05 12:00 UTC (multiple of 15m)
SYM = "BTC/USDC:USDC"
SPEC_HL = type(SPEC)(SYM, 0.00001, 1.0, 0.0125, 40, 10.0)


class Feed:
    """15m candles we control; higher timeframes flat-ish uptrend."""
    def __init__(self):
        self.m15 = list(100 + np.sin(np.arange(400) / 7))   # closes
        self.now = T0

    def snapshot(self, sym):
        end = (self.now // TF_MS["15m"]) * TF_MS["15m"]
        c = {"15m": ohlcv_frame(make_candles(self.m15, "15m", end_ms=end, wick=0.002))}
        for tf, step in (("1h", 0.0005), ("4h", 0.001), ("1d", 0.002)):
            n = 400
            c[tf] = ohlcv_frame(make_candles(list(80 * (1 + step) ** np.arange(n)), tf,
                                             end_ms=(self.now // TF_MS[tf]) * TF_MS[tf]))
        last = self.m15[-1]
        return Snapshot(SYM, self.now, c, last, last * 0.99995, last * 1.00005, 1, 1, 0.0000125, None, 1000, SPEC_HL)


class OneShotScanner:
    """Emits one long setup on the first scan (scanner logic itself is tested elsewhere)."""
    enabled = {"id_flush"}

    def __init__(self):
        self.done = False

    def scan(self, snap, extra=None):
        if self.done:
            return []
        self.done = True
        f, _ = compute_features(snap)
        f["15m"].update(low=f["price"] * 0.99, atr=f["price"] * 0.004)
        f["1h"]["atr"] = f["price"] * 0.006
        return [Setup(SYM, "id_flush", "long", 0.7, ["test flush"], f, snap.ts)]


class FakeAI:
    def __init__(self, decision="approve", challenge="none", size=1.0, manage_action="hold"):
        self.decision, self.challenge, self.size, self.manage_action = decision, challenge, size, manage_action
        self.managed, self.last_brief = [], None
        self.client = type("C", (), {"spend_summary": lambda self: {"mode": "stub", "spent_usd": 0, "cap_usd": 0}})()

    def intraday_review(self, coin, side, setup, plan, brief, imgs, lessons, track, note=""):
        self.last_brief = brief
        return {"decision": self.decision, "suggested_stop": None, "size_factor": self.size, "confidence": 0.6,
                "chart_read": {}, "key_variables": [], "reasons": f"fake {self.decision}"}

    def intraday_challenge(self, coin, side, analyst, brief):
        return {"severity": self.challenge, "objections": ["fake objection"] if self.challenge != "none" else []}

    def manage(self, position, brief, senior=False):
        self.managed.append(position)
        return {"action": self.manage_action, "new_stop": None, "escalate": False, "reasons": "fake manage"}

    def screen_headlines(self, items):
        return []

    def review_trade(self, t, decs):
        return {"cause": "noise", "what_happened": "x", "lesson": "fake lesson", "rule_change": None}


def make(cfg, tmp_path, ai_decision="approve", feed=None, **kw):
    cfg.raw["intraday"]["db"] = str(tmp_path / "id.db")
    ai = AIBundle(desk=FakeAI(ai_decision, **kw), memory=Memory(tmp_path / "m.db"), feed=None,
                  charts_dir=tmp_path / "c", eval_days=1, images=False)
    d = IntradayDesk(cfg, feed=feed or Feed(), alerter=Alerter({}), ai=ai)
    d.scanner = OneShotScanner()
    return d


def test_orders_fill_partial_then_breakeven_and_persist(cfg, tmp_path):
    feed = Feed()
    d = make(cfg, tmp_path, feed=feed)
    s = d.cycle(T0)
    assert any("ORDER LONG BTC" in a for a in s["actions"]) and len([a for a in s["actions"] if "ORDER" in a]) == 3
    o = d.accounts["id_plain"].orders[0]
    # restart: resting orders survive
    d2 = IntradayDesk(cfg, feed=feed, journal=Journal(tmp_path / "id.db"), alerter=Alerter({}), ai=d.ai)
    d2.scanner = OneShotScanner(); d2.scanner.done = True
    assert d2.accounts["id_plain"].orders and d2.accounts["id_plain"].orders[0].price == pytest.approx(o.price)
    # next bars: dip through the limit, then rally through the first target, then fall back to entry
    tp1 = o.tp1
    feed.m15 += [o.price * 0.998, tp1 * 1.002, o.price * 0.999, o.price * 0.999]   # last bar = still forming
    feed.now = T0 + 4 * 900_000
    s = d2.cycle(feed.now)
    acts = " ".join(s["actions"])
    assert "FILLED LONG BTC" in acts and "CLOSED LONG BTC (stop)" in acts
    t = d2.journal.trades("id_plain", "closed")[0]
    assert t["exit_reason"] == "stop" and t["net_pnl"] > 0      # half banked at 1.5R, rest stopped at breakeven
    assert "LESSON PROPOSED" in acts                             # AI account's trade got reviewed


def test_ai_veto_blocks_only_the_ai_account(cfg, tmp_path):
    d = make(cfg, tmp_path, ai_decision="veto")
    s = d.cycle(T0)
    assert any("[id_ai] AI VETO LONG BTC" in a for a in s["actions"])
    assert d.accounts["id_plain"].orders and not d.accounts["id_ai"].orders
    assert d.ai.memory.recent("id_ai")[0]["kind"] == "entry_long"


def test_same_bar_not_scanned_twice(cfg, tmp_path):
    d = make(cfg, tmp_path)
    d.cycle(T0)
    d.scanner.done = False               # scanner would fire again, but the bar was already scanned
    s = d.cycle(T0 + 60_000)
    assert not any("ORDER" in a for a in s["actions"])


def test_challenger_blocks_and_size_factor_shrinks(cfg, tmp_path):
    d = make(cfg, tmp_path, challenge="serious")
    s = d.cycle(T0)
    assert any("[id_ai] AI VETO" in a for a in s["actions"]) and not d.accounts["id_ai"].orders
    d2 = make(cfg, tmp_path / "b", size=0.5)
    d2.cycle(T0)
    full, half = d2.accounts["id_plain"].orders[0].qty, d2.accounts["id_ai"].orders[0].qty
    assert half == pytest.approx(full / 2, rel=0.05)


def test_brief_stored_and_shadow_recorded(cfg, tmp_path):
    d = make(cfg, tmp_path)
    d.cycle(T0)
    b = d.ai.desk.last_brief
    assert b["setup"] == "id_flush" and "structure" in b and "plan" in b and "levels" in b
    assert b["plan"]["cost_as_share_of_risk"] is not None and b["setup_record"]["backtest_2020_2026"]
    row = d.journal.db.execute("SELECT status, ai_verdict, challenger, brief_id FROM shadow").fetchone()
    assert row[0] == "ordered" and row[1] == "approve" and row[2] == "none" and row[3]


def test_trade_manager_exit_only_reduces_risk(cfg, tmp_path):
    feed = Feed()
    d = make(cfg, tmp_path, feed=feed, manage_action="exit")
    d.cycle(T0)
    o = d.accounts["id_ai"].orders[0]
    feed.m15 += [o.price * 0.998, o.price * 1.0005, o.price * 1.0005]
    feed.now = T0 + 3 * 900_000
    s = d.cycle(feed.now)
    assert "[id_ai] AI EXIT BTC" in s["actions"] and not d.accounts["id_ai"].positions
    assert d.accounts["id_plain"].positions                       # control account untouched


def test_filters_skip_setup_for_both_accounts(cfg, tmp_path):
    from crypto_desk.filters import FilterStore
    cfg.root = tmp_path
    FilterStore(tmp_path / "data" / "filters.json").save({"active": [{"id": 1, "title": "no flush", "setups": ["id_flush"],
        "side": "both", "conditions": [{"field": "rsi_1h", "op": ">", "value": -1}]}], "proposed": []})
    d = make(cfg, tmp_path)
    d.cycle(T0)
    assert not d.accounts["id_plain"].orders and not d.accounts["id_ai"].orders
    assert tuple(d.journal.db.execute("SELECT status, filter FROM shadow").fetchone()) == ("filtered", "no flush")


def test_aggr_account_mirrors_ai_verdicts_without_extra_calls(cfg, tmp_path):
    d = make(cfg, tmp_path)
    calls = []
    orig = d.ai.desk.intraday_review
    d.ai.desk.intraday_review = lambda *a, **k: calls.append(1) or orig(*a, **k)
    d.cycle(T0)
    assert len(calls) == 1                                   # one analyst call serves id_ai and id_aggr
    ai_o, ag_o = d.accounts["id_ai"].orders[0], d.accounts["id_aggr"].orders[0]
    assert ag_o.price == pytest.approx(ai_o.price) and ag_o.stop == pytest.approx(ai_o.stop)
    risk = lambda o: o.qty * abs(o.price - o.stop)
    assert risk(ag_o) == pytest.approx(3 * risk(ai_o), rel=0.1)   # 3% vs 1% of the same balance
    assert d.risk["id_aggr"].profile.max_leverage == 10


def test_aggr_account_inherits_ai_veto(cfg, tmp_path):
    d = make(cfg, tmp_path, ai_decision="veto")
    s = d.cycle(T0)
    assert any("[id_aggr] AI VETO" in a for a in s["actions"])
    assert d.accounts["id_plain"].orders and not d.accounts["id_ai"].orders and not d.accounts["id_aggr"].orders
    assert len(d.ai.memory.recent("id_aggr")) == 0           # verdict recorded once, on id_ai


def test_aggr_limits_are_looser_than_standard(cfg, tmp_path):
    d = make(cfg, tmp_path)
    ag, st = d.risk["id_aggr"].profile, d.risk["id_ai"].profile
    assert (ag.risk_per_trade, ag.daily_loss_stop, ag.weekly_loss_pause, ag.kill_switch_drawdown) == (0.03, 0.03, 0.20, 0.35)
    assert (st.risk_per_trade, st.weekly_loss_pause, st.kill_switch_drawdown) == (0.01, 0.08, 0.15)


# --- 8 Dec 2026 setup change: 4h breakout added, failed breakout dropped, flush on BTC only -------------------
def _donchian_features(close=110.0, trend=1):
    up = trend == 1
    return {"price": close, "4h": {"close": close, "hh55": 100.0, "ll55": 90.0, "atr": 2.0,
                                   "ema20": 105 if up else 95, "ema50": 100},
            "1d": {"close": 110 if up else 80, "sma200": 100},
            "15m": {"atr": 0.5, "close": close}, "1h": {"atr": 1.0}}


def test_donchian4h_fires_only_in_the_15_minutes_after_a_4h_close():
    from crypto_desk.scanner import Scanner
    sc = Scanner({"playbooks": ["id_donchian4h"], "max_spread_bps": 100, "chaos_atr_pct": 1.0,
                  "funding_extreme": 0.001})
    sc._stand_aside = lambda f, b, s: ([], 1.0)
    f = _donchian_features()
    h4 = 4 * 3_600_000
    t = (T0 // h4) * h4
    assert [s.direction for s in sc.scan_features(f, SYM, t + 60_000)] == ["long"]       # 00:01 after a close
    assert sc.scan_features(f, SYM, t + 16 * 60_000) == []                              # next 15m run: no repeat
    assert sc.scan_features({**f, "4h": {**f["4h"], "close": 99.0}}, SYM, t + 60_000) == []  # inside the range
    down = _donchian_features(close=85.0, trend=-1)
    assert [s.direction for s in sc.scan_features(down, SYM, t + 60_000)] == ["short"]


def test_donchian4h_plan_stop_two_4h_atr_and_three_day_hold():
    from crypto_desk.planner import intraday_plan
    f = _donchian_features()
    plan = intraday_plan({"symbol": SYM, "direction": "long", "playbook": "id_donchian4h", "score": 0.7,
                          "reasons": ["x"], "features": f})
    assert plan.stop == pytest.approx(110 - 2 * 2.0) and plan.max_hold_h == 72
    flush = intraday_plan({"symbol": SYM, "direction": "long", "playbook": "id_flush", "score": 0.7, "reasons": ["x"],
                           "features": {**f, "15m": {"atr": 0.5, "low": 109.0, "close": 110.0}}})
    assert flush.max_hold_h == 24


def test_setup_symbols_limit_flush_to_btc(cfg, tmp_path):
    d = make(cfg, tmp_path)
    assert cfg.raw["intraday"]["setups"] == ["id_flush", "id_donchian4h"]
    assert d._coin_allowed("id_flush", "BTC/USDC:USDC") and not d._coin_allowed("id_flush", "ETH/USDC:USDC")
    assert d._coin_allowed("id_donchian4h", "SOL/USDC:USDC") and d._coin_allowed("stand_aside", "ETH/USDC:USDC")


def test_extra_symbols_trade_on_intraday_only(cfg, tmp_path):
    d = make(cfg, tmp_path)
    assert d.symbols[:3] == list(cfg.symbols)
    assert "BNB/USDC:USDC" in d.symbols and "DOGE/USDC:USDC" in d.symbols
    assert "BNB/USDC:USDC" not in cfg.symbols          # daily desk unchanged
    assert not d._coin_allowed("id_flush", "DOGE/USDC:USDC") and d._coin_allowed("id_donchian4h", "BNB/USDC:USDC")


class FakeHub:
    def __init__(self, items):
        self.items = items

    def update(self, screen, now_ms):
        return self.items


def _news(sev, direction="negative", source="CISA", tier=1, coins=("ALL",), scope="market", ts=T0):
    return {"title": "Agencies warn Bitcoin cryptography at risk", "source": source, "tier": tier, "ts": ts,
            "severity": sev, "scale": 10, "direction": direction, "coins": list(coins), "scope": scope, "scored_ts": ts}


def test_news_actions_scale_with_severity():
    from crypto_desk.ai.news import news_actions
    coins = ["BTC", "ETH", "SOL"]
    a = news_actions([_news(6)], T0, coins)
    assert a["block"] == {c: {"long"} for c in coins} and a["close"]["ETH"] == {"long"} and a["size_factor"] == 0.5
    a = news_actions([_news(5, source="Decrypt", tier=2)], T0, coins)          # unconfirmed: 5 counts as 3
    assert a["block"] == {} and a["size_factor"] == 1.0
    a = news_actions([_news(4, direction="positive", coins=("BTC",), scope="coin")], T0, coins)
    assert a["block"] == {"BTC": {"short"}} and a["close"] == {} and a["size_factor"] == 1.0
    assert news_actions([_news(4, coins=("BTC",), scope="coin")], T0 + 13 * 3_600_000, coins)["block"] == {}  # 12h


def test_severe_news_blocks_setup_for_every_account(cfg, tmp_path):
    d = make(cfg, tmp_path)
    d.news_hub = FakeHub([_news(6)])
    s = d.cycle(T0)
    assert any("NEWS BLOCK long BTC" in a for a in s["actions"])
    assert not any(acct.orders for acct in d.accounts.values())               # rules and AI accounts alike


def test_severe_news_closes_trades_against_it_and_halves_size(cfg, tmp_path):
    feed = Feed()
    d = make(cfg, tmp_path, feed=feed)
    d.news_hub = FakeHub([_news(6, direction="positive")])                     # blocks/closes shorts only
    s = d.cycle(T0)
    o = d.accounts["id_plain"].orders[0]
    full = make(cfg, tmp_path / "b", feed=Feed())
    full.cycle(T0)
    assert o.qty == pytest.approx(full.accounts["id_plain"].orders[0].qty * 0.5, rel=0.02)
    feed.m15 += [o.price * 0.998, o.price * 1.001]                             # long fills
    feed.now = T0 + 2 * 900_000
    d.news_hub = FakeHub([_news(7, ts=feed.now)])                              # now severe negative news
    s = d.cycle(feed.now)
    assert any("NEWS EXIT LONG BTC" in a for a in s["actions"]) and not d.accounts["id_plain"].positions


def test_old_scale_news_is_shown_but_not_acted_on():
    from crypto_desk.ai.news import news_actions
    old = {**_news(3), "scale": None}
    assert news_actions([old], T0, ["BTC"])["block"] == {}


def _fake_range(feed):
    def rc(candles, *a, **k):
        p = feed.m15[-2]
        return {"side": "long", "level": {"price": 0.997 * p, "touches": 4, "strength": 3, "volume_node": False},
                "opposite": {"price": 1.03 * p}, "atr_1h": 0.01 * p, "atr_15m": 0.002 * p, "close": p,
                "range": None, "reasons": ["test bounce"]}
    return rc


def test_range_account_trades_only_range_setups_and_exits_when_the_range_breaks(cfg, tmp_path, monkeypatch):
    import crypto_desk.levels as lv
    feed = Feed()
    monkeypatch.setattr(lv, "range_candidate", _fake_range(feed))
    d = make(cfg, tmp_path, feed=feed)
    d.symbols = [SYM]
    d.scanner.done = True                                   # no main setups this run
    s = d.cycle(T0)
    orders = [a for a in s["actions"] if "ORDER" in a]
    assert orders == [a for a in orders if a.startswith("[id_range]")] and len(orders) == 1
    assert not d.accounts["id_plain"].orders and not d.accounts["id_ai"].orders
    o = d.accounts["id_range"].orders[0]
    assert o.playbook == "id_range" and o.target and o.tp1
    p = feed.m15[-2]
    feed.m15 += [0.999 * p, 0.996 * p, 0.996 * p]           # fill, then a 15m close below the level (stop not hit)
    feed.now = T0 + 3 * 900_000
    monkeypatch.setattr(lv, "range_candidate", lambda *a, **k: None)
    s = d.cycle(feed.now)
    acts = " ".join(s["actions"])
    assert "FILLED LONG BTC" in acts and "RANGE BROKE BTC" in acts and "(range_broke)" in acts
    assert not d.accounts["id_range"].positions


def test_range_candidates_over_the_daily_ai_cap_are_logged_not_reviewed(cfg, tmp_path, monkeypatch):
    import crypto_desk.levels as lv
    feed = Feed()
    monkeypatch.setattr(lv, "range_candidate", _fake_range(feed))
    cfg.raw["intraday"]["range"] = {**(cfg.raw["intraday"].get("range") or {}), "max_ai_calls_per_day": 1}
    d = make(cfg, tmp_path, feed=feed)
    d.symbols = [SYM]
    d.scanner.done = True
    d._set("range_slot:2026-12-05:0", "ETH")               # today's only review slot is already used
    s = d.cycle(T0)
    assert any("id_range long (throttled)" in x for x in s["setups"]) and not d.accounts["id_range"].orders
    assert d.ai.desk.last_brief is None                     # no AI call
    row = d.journal.db.execute("SELECT outcome FROM decisions WHERE account='id_range'").fetchone()
    assert row[0] == "throttled"
    assert d.journal.db.execute("SELECT COUNT(*) FROM shadow WHERE playbook='id_range'").fetchone()[0] >= 1


def test_live_checks_review_ai_position_on_events_with_debounce(cfg, tmp_path):
    feed = Feed()
    d = make(cfg, tmp_path, feed=feed)
    d.cycle(T0)
    o = d.accounts["id_ai"].orders[0]
    feed.m15 += [o.price * 0.998, o.price * 1.0005, o.price * 1.0005]
    feed.now = T0 + 3 * 900_000
    d.cycle(feed.now)                                                # fills; hourly review happens here
    p = d.accounts["id_ai"].positions[0]
    n = len(d.ai.desk.managed)
    feed.m15[-1] = p.stop + 0.1 * abs(p.entry - p.stop)              # forming candle: close to the stop
    s = d.live_cycle(feed.now + 16 * 60_000)
    assert len(d.ai.desk.managed) == n + 1 and "stop" in d.ai.desk.managed[-1]["why_now"]
    assert s["mode"] == "live" and s["manager_events"]
    d.live_cycle(feed.now + 18 * 60_000)                             # still near the stop: debounced (15 min)
    assert len(d.ai.desk.managed) == n + 1
    d.live_cycle(feed.now + 32 * 60_000)
    assert len(d.ai.desk.managed) == n + 2


def test_snapshot_adds_flat_forming_candle_after_a_quiet_close():
    import time as _t
    from crypto_desk.feed import MarketFeed
    f = MarketFeed.__new__(MarketFeed)
    now = int(_t.time() * 1000)
    end = now // 900_000 * 900_000
    rows = [[end - 900_000 * (i + 1), 1, 2, 0.5, 1.5, 10] for i in range(5)][::-1]   # last candle closed at `end`
    f.timeframes, f.limit, f.specs = ["15m"], 5, {SYM: SPEC_HL}
    f.fetch_candles = lambda s, tf, n: [r[:] for r in rows]
    f.oi_history = {SYM: []}
    f.ex = type("E", (), {"fetch_order_book": lambda self, s, limit: {"bids": [[1.4, 1]], "asks": [[1.6, 1]]},
                          "fetch_funding_rate": lambda self, s: {}, "fetch_open_interest": lambda self, s: {"openInterestAmount": 1, "timestamp": now}})()
    f._call = lambda fn, *a, **kw: fn(*a, **kw)
    sn = f.snapshot(SYM)
    m = sn.candles["15m"]
    assert int(m["ts"].iloc[-1]) == end and int(m["ts"].iloc[-2]) == end - 900_000 and m["volume"].iloc[-1] == 0
