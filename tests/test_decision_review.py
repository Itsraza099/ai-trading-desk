import json
import sqlite3

import pandas as pd

from crypto_desk.decision_review import DecisionReviewer, label, stages_of
from crypto_desk.shadow import Shadow

H = 3_600_000


def _row(db, **kw):
    base = dict(ts=0, symbol="ETH/USDC:USDC", playbook="id_flush", direction="long", price=100.0, limit_price=100.0,
                stop=99.0, tp1=101.5, trail_atr=1.0, trail_mult=2.0, max_hold_h=24, status="candidate", eval_ts=1,
                filled=1, r_net=1.4, exit_reason="trail", mfe_r=2.0, mae_r=-0.3)
    base.update(kw)
    cols = ",".join(base)
    db.execute(f"INSERT INTO shadow ({cols}) VALUES ({','.join('?' * len(base))})", list(base.values()))
    db.commit()


def test_stages_and_labels():
    assert stages_of({"status": "filtered", "filter": "news 5/10: x"}) == ["news_block"]
    assert stages_of({"status": "filtered", "filter": "skip low volume"}) == ["filter_block"]
    assert stages_of({"status": "ordered", "ai_verdict": "veto"}) == ["ai_veto", "rules_order"]
    assert stages_of({"status": "rejected_risk", "ai_verdict": "approve", "challenger": "serious"}) == ["challenger_block", "risk_block"]
    assert stages_of({"status": "candidate", "filter": "range AI cost cap", "playbook": "id_range"}) == ["cost_cap"]
    assert label("skip", 1, 1.4) == ("wrong", -1.4) and label("skip", 1, -1.0) == ("right", 1.0)
    assert label("take", 1, 0.8) == ("right", 0.8) and label("take", 0, None) == ("no_difference", 0.0)


def test_label_new_and_ai_queue(tmp_path):
    db = sqlite3.connect(tmp_path / "i.db")
    Shadow(db)
    rv = DecisionReviewer(db, {"max_ai_reviews_per_day": 1})
    now = 30 * H
    _row(db, ts=0, ai_verdict="veto", status="ordered", r_net=1.4)              # missed winner: clear mistake
    _row(db, ts=15 * 60_000, ai_verdict="approve", status="ordered", r_net=-1.02)  # approval that lost a full R
    _row(db, ts=28 * H, ai_verdict="veto", r_net=2.0)                          # too recent to judge
    ts = [i * 900_000 for i in range(200)]
    bars = pd.DataFrame({"ts": ts, "close": [100 + i * 0.01 for i in range(200)]})
    assert rv.label_new({"ETH/USDC:USDC": bars}, now) == 4
    rows = {(r[0], r[1]): r for r in db.execute("SELECT ts, stage, verdict, r_effect, clear_mistake, move_4h_pct FROM decision_reviews")}
    assert rows[(0, "ai_veto")][2:5] == ("wrong", -1.4, 1) and rows[(0, "ai_veto")][5] > 0
    assert rows[(0, "rules_order")][2:5] == ("right", 1.4, 0)
    assert rows[(15 * 60_000, "ai_approve")][2] == "wrong" and rows[(15 * 60_000, "ai_approve")][4] == 1
    due = rv.due_for_ai(now)
    assert len(due) == 1 and due[0]["stage"] == "ai_veto"           # biggest miss first, capped at 1 a day
    case = rv.case(due[0], None)
    assert case["outcome"]["result_r_net_of_costs"] == 1.4 and case["call"] == "Chart Analyst veto"
    rv.store_ai(due[0]["id"], {"why_wrong": "x", "lesson": None}, None, now)
    assert rv.due_for_ai(now) == []                                    # daily cap reached
    assert rv.due_for_ai(now + 24 * H)[0]["stage"] == "ai_approve"
    s = rv.summary()
    assert s["by_stage"]["ai_veto"]["wrong"] == 1 and s["by_stage"]["rules_order"]["right"] == 2 - 1
    assert rv.label_new({"ETH/USDC:USDC": bars}, now) == 0             # each call labelled once


def test_auto_apply_gate():
    from crypto_desk.strategist import passes_gate
    m = lambda pf, ret, n: {"profit_factor": pf, "return_pct": ret, "trades": n}  # noqa: E731
    ev = {"verdict": "helps", "in_sample": {"baseline": m(1.1, 5, 300), "with_rule": m(1.2, 6, 250), "trades_removed_pct": 17},
          "out_of_sample": {"baseline": m(1.0, 0, 100), "with_rule": m(1.2, 4, 70), "trades_removed_pct": 30}}
    assert passes_gate(ev, {})[0]
    ev["out_of_sample"]["trades_removed_pct"] = 70
    ok, why = passes_gate(ev, {})
    assert not ok and "at most 50%" in why
    ev["out_of_sample"]["trades_removed_pct"] = 30
    ev["in_sample"]["with_rule"]["profit_factor"] = 1.0
    assert not passes_gate(ev, {})[0]


def test_learner_scores_news_and_levels(tmp_path):
    from crypto_desk.learning import Learner, load
    db = sqlite3.connect(tmp_path / "i.db")
    db.executescript("CREATE TABLE briefs (id INTEGER PRIMARY KEY, ts INTEGER, symbol TEXT, brief TEXT);")
    Shadow(db)
    L = Learner(db, tmp_path)
    ts = [i * 900_000 for i in range(400)]
    close = [100 + i * 0.05 for i in range(400)]                      # steady rise
    bars = pd.DataFrame({"ts": ts, "open": close, "high": [c + 0.2 for c in close], "low": [c - 0.2 for c in close], "close": close})
    items = [{"title": "big positive", "scored_ts": 1 * H, "severity": 5, "direction": "positive", "coins": ["BTC"]},
             {"title": "too new", "scored_ts": 90 * H, "severity": 7, "direction": "negative", "coins": ["ALL"]}]
    assert L.score_news(items, {"BTC/USDC:USDC": bars}, 95 * H) == 1
    cal = L.news_calibration()
    assert cal[0]["severity"] == "4-5" and cal[0]["direction_right_pct"] == 100
    brief = {"support_resistance": {"atr_1h": 1.0, "support": [{"price": 99.9, "strength": 3}], "resistance": [{"price": 140, "strength": 2}]}}
    db.execute("INSERT INTO briefs VALUES (1, 0, 'BTC/USDC:USDC', ?)", (json.dumps(brief),))
    assert L.score_levels({"BTC/USDC:USDC": bars}, 95 * H) == 2
    rel = {r["strength"]: r for r in L.level_reliability()}
    assert rel[3]["touched"] == 1 and rel[3]["held"] == 1 and rel[2]["touched"] == 0
    out = L.rollup(95 * H, None, [{"after": {"complete": True, "best_pct": 1.0, "worst_pct": 0.2}}])
    assert out["close_calls_7d"]["would_have_worked"] == 1 and load(tmp_path)["levels_30d"]


def test_lesson_trial_kept_or_removed(tmp_path):
    from crypto_desk.ai.memory import Memory
    from crypto_desk.decision_review import trial_verdict
    db = sqlite3.connect(tmp_path / "i.db")
    Shadow(db)
    DecisionReviewer(db)
    def add(i, ts, verdict):
        db.execute("INSERT INTO decision_reviews (shadow_id, stage, ts, symbol, playbook, direction, call, verdict) "
                   "VALUES (?, 'ai_veto', ?, 'BTC/USDC:USDC', 'id_flush', 'long', 'skip', ?)", (i, ts, verdict))
    for i in range(10):                                         # before: 6 of 10 right
        add(i, i * H, "right" if i < 6 else "wrong")
    start = 20 * H
    for i in range(9):
        add(100 + i, start + i * H, "right")
    assert trial_verdict(db, start)["done"] is False            # only 9 calls so far
    add(200, start + 30 * H, "wrong")                           # 9 of 10 right after: keep
    v = trial_verdict(db, start)
    assert v["done"] and v["keep"] and v["after_pct"] == 90 and v["before_pct"] == 60
    db.execute("UPDATE decision_reviews SET verdict='wrong' WHERE shadow_id >= 100 AND shadow_id < 106")
    assert trial_verdict(db, start)["keep"] is False            # 3 of 10: removed
    m = Memory(tmp_path / "m.db")
    lid = m.add_lesson("id_ai", "Do not veto on RSI alone in strong trends.", "decision review")
    m.set_lesson(lid, "trial")
    assert "(on trial)" in m.approved_lessons_text() and m.lessons("trial")[0]["approved_ts"]
    t0 = m.lessons("trial")[0]["approved_ts"]
    m.set_lesson(lid, "approved")
    assert m.lessons("approved")[0]["approved_ts"] == t0        # kept trial keeps its start time
