import json
from types import SimpleNamespace

import numpy as np
import pytest

from crypto_desk.ai.client import AIClient, AIError, BudgetExceeded, cost_usd
from crypto_desk.ai.memory import Memory
from crypto_desk.ai.news import decide, prefilter
from crypto_desk.alerts import Alerter
from crypto_desk.daily_desk import DAY_MS, HOUR_MS, AIBundle, DailyDesk, Store
from test_daily_desk import T0, UP, FakeSource

SCHEMA = {"type": "object", "properties": {"x": {"type": "integer"}}, "required": ["x"], "additionalProperties": False}


# ---------------------------------------------------------------------------- client
class FakeSDK:
    def __init__(self, text='{"x": 1}', stop="end_turn"):
        self.calls, self.text, self.stop = [], text, stop
        outer = self

        class _M:
            def create(self, **kw):
                outer.calls.append(kw)
                return SimpleNamespace(stop_reason=outer.stop, content=[SimpleNamespace(type="text", text=outer.text)],
                                       usage=SimpleNamespace(input_tokens=1000, output_tokens=200,
                                                             cache_read_input_tokens=3000, cache_creation_input_tokens=0))
        self.messages = _M()
        self.beta = SimpleNamespace(messages=_M())


def test_stub_mode_costs_nothing(tmp_path):
    c = AIClient({"mode": "stub"}, tmp_path / "u.db")
    assert c.ask("analyst", "claude-sonnet-5-5", "sys", "hi", SCHEMA, lambda: {"x": 7}) == {"x": 7}
    assert c.spent_this_month() == 0


def test_live_request_shape_cost_and_cap(tmp_path):
    sdk = FakeSDK()
    c = AIClient({"mode": "live", "monthly_cap_usd": 1.0}, tmp_path / "u.db", sdk_client=sdk)
    out = c.ask("analyst", "claude-sonnet-5-5", "SYSTEM", "question", SCHEMA, lambda: {}, images=[b"png"])
    assert out == {"x": 1}
    kw = sdk.calls[0]
    assert kw["model"] == "claude-sonnet-5-5" and kw["fallbacks"] == "default"
    assert "cache_control" not in kw["system"][0]          # rarely-called agents: no cache write (9 Dec)
    assert kw["output_config"]["format"] == {"type": "json_schema", "schema": SCHEMA}
    blocks = kw["messages"][0]["content"]
    assert blocks[0]["type"] == "image" and blocks[-1] == {"type": "text", "text": "question"}
    expected = cost_usd("claude-sonnet-5-5", {"input_tokens": 1000, "output_tokens": 200, "cache_read_input_tokens": 3000})
    assert c.spent_this_month() == pytest.approx(expected) and expected == pytest.approx(0.0043)
    # haiku goes through the plain endpoint (no fallbacks)
    c.ask("news", "claude-haiku-5-5", "S", "t", SCHEMA, lambda: {})
    assert "fallbacks" not in sdk.calls[1]
    # cap reached -> no more calls
    c.cap = c.spent_this_month()
    with pytest.raises(BudgetExceeded):
        c.ask("analyst", "claude-sonnet-5-5", "S", "t", SCHEMA, lambda: {})
    assert len(sdk.calls) == 2


def test_live_with_zero_cap_never_calls(tmp_path):
    sdk = FakeSDK()
    with pytest.raises(BudgetExceeded):
        AIClient({"mode": "live", "monthly_cap_usd": 0}, tmp_path / "u.db", sdk).ask("a", "m", "s", "t", SCHEMA, dict)
    assert sdk.calls == []


def test_refusal_and_bad_json_raise(tmp_path):
    with pytest.raises(AIError):
        AIClient({"mode": "live", "monthly_cap_usd": 5}, tmp_path / "a.db", FakeSDK(stop="refusal")).ask(
            "a", "claude-haiku-5-5", "s", "t", SCHEMA, dict)
    with pytest.raises(AIError):
        AIClient({"mode": "live", "monthly_cap_usd": 5}, tmp_path / "b.db", FakeSDK(text="not json")).ask(
            "a", "claude-haiku-5-5", "s", "t", SCHEMA, dict)


# ---------------------------------------------------------------------------- memory
def test_decision_scoring_and_lessons(tmp_path):
    m = Memory(tmp_path / "m.db")
    m.record("ai", "BTC", "analyst", "entry", "approve", 100, {}, ts=0)
    m.record("ai", "BTC", "analyst", "entry", "veto", 100, {}, ts=0)
    m.record("ai", "ETH", "analyst", "position", "hold", 100, {}, ts=0)
    assert m.evaluate(3 * DAY_MS, {"BTC": 110, "ETH": 90}) == 0          # not 7 days old yet
    assert m.evaluate(8 * DAY_MS, {"BTC": 110, "ETH": 90}) == 3
    acc = m.accuracy("ai")
    assert acc["analyst:approve"]["right"] == 1 and acc["analyst:veto"]["right"] == 0   # vetoed a winner
    assert "analyst:hold" not in acc
    m.add_review("ai", "BTC", {"pnl": -2}, {"cause": "trend_failed", "lesson": "Avoid buying right under resistance",
                                           "rule_change": None})
    assert m.approved_lessons_text() == "(no approved lessons yet)"
    lid = m.lessons("proposed")[0]["id"]
    assert m.set_lesson(lid, "approved")
    assert "Avoid buying right under resistance" in m.approved_lessons_text()


# ---------------------------------------------------------------------------- news
def test_prefilter_and_confirmation_rules():
    items = prefilter([{"title": "SEC fines a bank over loans", "source": "SEC", "tier": 1},
                       {"title": "Bitcoin to zero says random account", "source": "X", "tier": 2},
                       {"title": "Bitcoin to zero says random account", "source": "Y", "tier": 2}])
    assert len(items) == 1                                                  # non-crypto dropped, duplicate dropped
    one = [{"title": "Major exchange hacked, withdrawals halted", "source": "CoinDesk", "tier": 2, "severity": 3,
            "direction": "negative", "coins": ["BTC"]}]
    assert decide(one, 0)["exit"] == {}                                     # single unconfirmed outlet: no action
    two = one + [{"title": "Exchange hacked as withdrawals halted", "source": "The Block", "tier": 2, "severity": 3,
                  "direction": "negative", "coins": ["BTC"]}]
    act = decide(two, 0)
    assert "BTC" in act["exit"] and act["block_until"]["BTC"] == 48 * HOUR_MS
    reg = [{"title": "SEC sues major crypto exchange", "source": "SEC", "tier": 1, "severity": 2,
            "direction": "negative", "coins": ["BTC", "ETH"]}]
    act = decide(reg, 0)
    assert act["exit"] == {} and act["block_until"]["ETH"] == 24 * HOUR_MS   # official source: confirmed


# ---------------------------------------------------------------------------- desk integration
class FakeAIDesk:
    def __init__(self, entry="approve", challenge="none", position="hold", news=(), lesson="lesson X", stop=None,
                 budget=False):
        self.entry, self.ch, self.pos, self.news, self.lesson, self.stop = entry, challenge, position, news, lesson, stop
        self.budget, self.prompts = budget, []
        self.client = SimpleNamespace(spend_summary=lambda: {"mode": "stub", "spent_usd": 0.0, "cap_usd": 5.0})

    def entry_review(self, coin, feats, rule_stop, imgs, news, lessons, track):
        if self.budget:
            raise BudgetExceeded("cap reached")
        self.prompts.append(lessons)
        return {"decision": self.entry, "suggested_stop": self.stop, "confidence": 0.7,
                "chart_read": {"trend": "up"}, "reasons": f"fake {self.entry}"}

    def challenge(self, coin, feats, news):
        return {"severity": self.ch, "objections": ["resistance overhead", "weak volume"] if self.ch != "none" else []}

    def position_review(self, coin, feats, entry, stop, imgs, news, lessons, track):
        new = None
        if self.pos == "tighten_stop":
            new = feats["close"] * 0.99
        return {"action": self.pos, "new_stop": new, "chart_read": {}, "reasons": f"fake {self.pos}"}

    def review_trade(self, trade, decisions):
        return {"cause": "trend_failed", "what_happened": "x", "lesson": self.lesson, "rule_change": None}

    def screen_headlines(self, items):
        return [dict(x) for x in self.news]


class FakeFeed:
    def __init__(self, items=()):
        self.items = list(items)

    def fetch(self, now_ms=None):
        return [dict(x) for x in self.items]


def ai_desk(cfg, tmp_path, src, fake, feed=None):
    al = Alerter({"telegram": False, "email": False})
    bundle = AIBundle(desk=fake, memory=Memory(tmp_path / "mem.db"), feed=feed or FakeFeed(),
                      charts_dir=tmp_path / "charts", eval_days=7, images=False)
    return DailyDesk(cfg, src, al, Store(tmp_path / "ai.db"), account="ai_sma200", ai=bundle), al, bundle


T1 = T0 + DAY_MS + HOUR_MS


def test_ai_veto_blocks_buy(cfg, tmp_path):
    d, al, b = ai_desk(cfg, tmp_path, FakeSource({"BTC": UP, "ETH": UP}), FakeAIDesk(entry="veto"))
    rep = d.run(T1)
    assert rep["actions"] == ["AI VETO BUY BTC", "AI VETO BUY ETH"]
    assert d.store.load().sleeve("BTC").pos == 0
    assert b.memory.recent("ai_sma200")[0]["verdict"] == "veto"


def test_ai_challenger_serious_blocks_buy(cfg, tmp_path):
    d, _, _ = ai_desk(cfg, tmp_path, FakeSource({"BTC": UP, "ETH": UP}), FakeAIDesk(challenge="serious"))
    assert d.run(T1)["actions"] == ["AI VETO BUY BTC (challenger)", "AI VETO BUY ETH (challenger)"]


def test_ai_approve_buys_and_tighten_only_tightens(cfg, tmp_path):
    src = FakeSource({"BTC": UP, "ETH": UP})
    plain, _ = DailyDesk(cfg, src, Alerter({}), Store(tmp_path / "plain.db")), None
    plain.run(T1)
    rule_stop = plain.store.load().sleeve("BTC").stop
    tight = UP[-1] * 0.97
    d, _, _ = ai_desk(cfg, tmp_path, src, FakeAIDesk(entry="tighten_stop", stop=tight))
    assert d.run(T1)["actions"] == ["BUY BTC", "BUY ETH"]
    assert d.store.load().sleeve("BTC").stop == pytest.approx(tight) and tight > rule_stop
    # a "tighter" stop that is actually looser is ignored
    d2, _, _ = ai_desk(cfg, tmp_path / "x", src, FakeAIDesk(entry="tighten_stop", stop=rule_stop * 0.5))
    d2.run(T1)
    assert d2.store.load().sleeve("BTC").stop == pytest.approx(rule_stop, rel=1e-3)


def test_ai_position_review_tightens_then_exits_and_proposes_lesson(cfg, tmp_path):
    src = FakeSource({"BTC": UP, "ETH": UP})
    fake = FakeAIDesk()
    d, al, b = ai_desk(cfg, tmp_path, src, fake)
    d.run(T1)
    src.end += DAY_MS
    src.closes = {c: UP + [UP[-1] * 1.01] for c in ("BTC", "ETH")}
    src.mid = {c: UP[-1] * 1.01 for c in ("BTC", "ETH")}
    fake.pos = "tighten_stop"
    rep = d.run(T1 + DAY_MS)
    assert "AI TIGHTEN STOP BTC" in rep["actions"]
    src.end += DAY_MS
    fake.pos = "exit"
    rep = d.run(T1 + 2 * DAY_MS)
    assert "AI EXIT BTC" in rep["actions"] and any(a.startswith("LESSON PROPOSED") for a in rep["actions"])
    assert d.store.load().sleeve("BTC").pos == 0
    # approve the lesson -> it reaches the analyst's next prompt
    lid = b.memory.lessons("proposed")[0]["id"]
    b.memory.set_lesson(lid, "approved")
    src.end += DAY_MS
    fake.pos = "hold"
    src.closes = {c: UP + [UP[-1] * 1.01, UP[-1] * 1.02, UP[-1] * 1.03] for c in ("BTC", "ETH")}
    d.run(T1 + 3 * DAY_MS)       # blocked after ai_exit? no: ai_exit doesn't block, so the rule re-buys after review
    assert "lesson X" in fake.prompts[-1]


def test_news_block_and_news_exit(cfg, tmp_path):
    src = FakeSource({"BTC": UP, "ETH": UP})
    severe = [{"title": "Exchange hacked, Bitcoin withdrawals halted", "source": s, "tier": 2, "ts": T1,
               "severity": 3, "direction": "negative", "coins": ["BTC"]} for s in ("CoinDesk", "The Block")]
    fake = FakeAIDesk()
    feed = FakeFeed()
    d, al, b = ai_desk(cfg, tmp_path, src, fake, feed)
    d.run(T1)                                   # buys both
    assert d.store.load().sleeve("BTC").pos == 1
    feed.items = [{k: v for k, v in x.items() if k in ("title", "source", "tier", "ts")} for x in severe]
    fake.news = severe
    rep = d.run(T1 + HOUR_MS)
    assert "AI NEWS EXIT BTC" in rep["actions"] and "AI NEWS: buys of BTC paused" in rep["actions"]
    assert d.store.load().sleeve("BTC").pos == 0 and d.store.load().sleeve("ETH").pos == 1
    # next daily close: rule wants BTC, but the news block holds it back
    src.end += DAY_MS
    rep = d.run(T1 + DAY_MS)
    assert "AI SKIP BUY BTC (news)" in rep["actions"]


def test_budget_cap_falls_back_to_plain_rule_and_alerts_once(cfg, tmp_path):
    src = FakeSource({"BTC": UP, "ETH": UP})
    d, al, _ = ai_desk(cfg, tmp_path, src, FakeAIDesk(budget=True))
    rep = d.run(T1)
    assert rep["actions"].count("AI CAP REACHED") == 1 and "BUY BTC" in rep["actions"] and "BUY ETH" in rep["actions"]


def test_status_shows_ai_line(cfg, tmp_path):
    d, _, _ = ai_desk(cfg, tmp_path, FakeSource({"BTC": UP, "ETH": UP}), FakeAIDesk())
    d.run(T1)
    assert "AI (stub): spent 0.00 of 5.00 USD" in d.status_text()


def test_real_stub_agents_run_end_to_end(cfg, tmp_path):
    """The real AIDesk + AIClient in stub mode, real chart features, no network."""
    from crypto_desk.daily_desk import build_ai
    src = FakeSource({"BTC": UP, "ETH": UP})
    b = build_ai(cfg)
    d = DailyDesk(cfg, src, Alerter({}), Store(tmp_path / "s.db"), account="ai_sma200", ai=b)
    rep = d.run(T1)
    assert any(a.startswith(("BUY", "AI VETO", "AI SKIP")) for a in rep["actions"])
    assert len(b.memory.recent("ai_sma200")) >= 2


def test_cap_alerts_at_80_and_100_once(tmp_path):
    sent = []
    c = AIClient({"mode": "live", "monthly_cap_usd": 0.01}, tmp_path / "u.db", FakeSDK(), notify=lambda s, b: sent.append(s))
    c.ask("a", "claude-sonnet-5-5", "s", "t", SCHEMA, dict)     # 0.0043 -> 43%
    assert sent == []
    c.ask("a", "claude-sonnet-5-5", "s", "t", SCHEMA, dict)     # 86%
    assert sent == ["AI spend 80% of cap"]
    c.ask("a", "claude-sonnet-5-5", "s", "t", SCHEMA, dict)     # 129%
    assert sent == ["AI spend 80% of cap", "AI spend 100% of cap"]
    with pytest.raises(BudgetExceeded):
        c.ask("a", "claude-sonnet-5-5", "s", "t", SCHEMA, dict)


def test_lesson_effect_before_after(tmp_path):
    m = Memory(tmp_path / "m.db")
    m.add_review("x", "BTC", {}, {"cause": "c", "lesson": "L1", "rule_change": None})
    m.set_lesson(1, "approved")
    t = m.lessons("approved")[0]["approved_ts"]
    for i, ok in enumerate([0, 0, 1]):
        m.record("x", "BTC", "analyst", "entry_long", "approve", 100, {}, ts=t - (i + 1) * 3_600_000)
    for i in range(3):
        m.record("x", "BTC", "analyst", "entry_long", "approve", 100, {}, ts=t + (i + 1) * 3_600_000)
    m.db.execute("UPDATE ai_decisions SET correct = CASE WHEN ts < ? THEN (id = 3) ELSE 1 END, eval_ts = 1", (t,))
    m.db.commit()
    e = m.lesson_effect()[0]
    assert e["before"] == {"n": 3, "hit_pct": 33} and e["after"] == {"n": 3, "hit_pct": 100}


def test_strategist_validates_tests_and_stores(cfg, tmp_path):
    from crypto_desk import strategist
    from crypto_desk.filters import FilterStore

    class Desk:
        def strategize(self, d):
            return {"summary": "s", "proposals": [
                {"title": "skip asia", "rationale": "r", "setups": [], "side": "both",
                 "conditions": [{"field": "session", "op": "in", "value": ["asia"]}]},
                {"title": "bad", "rationale": "r", "setups": [], "side": "both",
                 "conditions": [{"field": "moon_phase", "op": ">", "value": 1}]}]}

    class Lab:
        def evaluate(self, rules):
            return {"verdict": "helps", "periods": {"out_of_sample": "x"},
                    "out_of_sample": {"baseline": {"profit_factor": 0.9, "return_pct": -5},
                                      "with_rule": {"profit_factor": 1.1, "return_pct": 3}, "trades_removed_pct": 20}}
    cfg.raw["intraday"]["db"] = str(tmp_path / "i.db")
    al = Alerter({})
    rep = strategist.run(cfg, Desk(), Lab(), al)
    assert rep["proposals"][1]["rejected"] == ["unknown field moon_phase"]
    prop = FilterStore(cfg.root / "data" / "filters.json").load()["proposed"]
    assert len(prop) == 1 and prop[0]["evidence"]["verdict"] == "helps"
    assert any("Rule proposal #1" in s for s, _ in al.sent)


def test_strategist_auto_applies_rules_that_pass_the_gate(cfg, tmp_path):
    from crypto_desk import changelog, strategist
    from crypto_desk.filters import FilterStore

    class Desk:
        def strategize(self, d):
            assert "decision_accuracy" in d
            return {"summary": "s", "proposals": [{"title": "skip asia", "rationale": "r", "setups": [], "side": "both",
                                                   "conditions": [{"field": "session", "op": "in", "value": ["asia"]}]}]}

    m = lambda pf, ret, n: {"profit_factor": pf, "return_pct": ret, "trades": n}  # noqa: E731
    class Lab:
        def evaluate(self, rules):
            return {"verdict": "helps", "periods": {"out_of_sample": "x"},
                    "in_sample": {"baseline": m(1.0, 2, 400), "with_rule": m(1.1, 4, 330), "trades_removed_pct": 18},
                    "out_of_sample": {"baseline": m(0.9, -5, 120), "with_rule": m(1.1, 3, 95), "trades_removed_pct": 21}}
    cfg.raw["intraday"]["db"] = str(tmp_path / "i.db")
    cfg.raw["learning"] = {"auto_apply_rules": {"enabled": True}}
    al = Alerter({})
    strategist.run(cfg, Desk(), Lab(), al)
    act = FilterStore(cfg.root / "data" / "filters.json").active()
    assert len(act) == 1 and act[0]["title"] == "skip asia"
    assert any("AUTO-APPLIED" in s for s, _ in al.sent)
    log = changelog.read(cfg.root)
    assert log[0]["kind"] == "rule_auto_applied" and "filters remove" in log[0]["undo"]
