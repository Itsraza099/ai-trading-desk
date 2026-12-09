"""Decision reviewer: every call the desk made on a setup (take it or skip it) is checked once the outcome is known.

Builds on shadow scoring, which already replays every setup's would-be trade (same entry, stop, targets, fees and
max hold) whether or not it traded. For each setup this records who decided what, and labels the call:

  skip calls (AI veto, challenger block, news block, filter, stand-aside, risk block, cost cap)
      right  = the trade would have lost (R saved = the loss avoided)
      wrong  = the trade would have won  (R cost = the win missed)
  take calls (AI approval, rules order)
      right  = it made money; wrong = it lost
  an order that would never have filled is "no difference".

Plus the price move 4h and 24h after the signal, in the trade's direction.

Clear AI mistakes (a veto or block that would have won >= 1R, an approval that lost a full R) get a short written
review from the reviewer model: why the call was wrong, which brief variables misled it, and at most one proposed
lesson. Lessons go into the normal approval queue; nothing reaches the analyst until the owner approves it.
The number of written reviews per day is capped to keep the AI bill small.
"""
from __future__ import annotations

import json
import sqlite3
import time

import pandas as pd

HOUR = 3_600_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS decision_reviews (id INTEGER PRIMARY KEY AUTOINCREMENT, shadow_id INTEGER, stage TEXT,
    ts INTEGER, symbol TEXT, playbook TEXT, direction TEXT, call TEXT, filled INTEGER, r_net REAL, r_effect REAL,
    verdict TEXT, move_4h_pct REAL, move_24h_pct REAL, mfe_r REAL, mae_r REAL, exit_reason TEXT, detail TEXT,
    clear_mistake INTEGER, ai_review TEXT, lesson_id INTEGER, reviewed_ts INTEGER, UNIQUE(shadow_id, stage));
"""
# who made the call, in plain words (also used by the dashboard)
STAGES = {
    "news_block": ("News block", "skip"), "filter_block": ("Filter", "skip"), "stand_aside": ("Stand-aside guard", "skip"),
    "cost_cap": ("AI cost cap", "skip"), "ai_veto": ("Chart Analyst veto", "skip"),
    "challenger_block": ("Risk Challenger block", "skip"), "risk_block": ("Risk layer block", "skip"),
    "ai_approve": ("Chart Analyst approval", "take"), "rules_order": ("Rules account order", "take"),
}
AI_STAGES = ("ai_veto", "challenger_block", "ai_approve", "news_block")   # calls an AI made (news: the News Scout)
MISS_R = 1.0         # a skip that would have won at least this much is a clear mistake
LOSS_R = -0.95       # a take that lost (about) a full R is a clear mistake


def stages_of(row: dict) -> list[str]:
    """Every decision made on one shadow-scored setup."""
    f, st = (row.get("filter") or ""), row.get("status")
    if st == "stand_aside":
        return ["stand_aside"]
    if st == "filtered":
        return ["news_block" if f.startswith("news") else "filter_block"]
    if f and not row.get("ai_verdict"):          # logged, shadow-scored, but the AI was not asked (cost cap)
        return ["cost_cap"]
    out = []
    v = row.get("ai_verdict")
    if v == "veto":
        out.append("ai_veto")
    elif v:
        out.append("challenger_block" if row.get("challenger") == "serious" else "ai_approve")
    if st == "rejected_risk":
        out.append("risk_block")
    elif st == "ordered":
        out.append("rules_order")
    return out


def label(call: str, filled, r_net) -> tuple[str, float | None]:
    if not filled or r_net is None:
        return "no_difference", 0.0
    if call == "skip":
        return ("right" if r_net <= 0 else "wrong"), round(-r_net, 3)
    return ("right" if r_net > 0 else "wrong"), round(r_net, 3)


def _move(bars: pd.DataFrame | None, ts: int, price: float, sign: int, hours: int) -> float | None:
    if bars is None or not len(bars) or not price:
        return None
    after = bars[bars["ts"] >= ts + hours * HOUR - 900_000]
    if not len(after) or int(bars["ts"].iloc[-1]) < ts + hours * HOUR - 900_000:
        return None
    return round((float(after["close"].iloc[0]) / price - 1) * 100 * sign, 2)


class DecisionReviewer:
    def __init__(self, db: sqlite3.Connection, cfg: dict | None = None):
        self.db = db
        self.db.executescript(SCHEMA)
        cfg = cfg or {}
        self.wait_h = float(cfg.get("wait_hours", 24))              # judge after at least this long
        self.max_ai = int(cfg.get("max_ai_reviews_per_day", 3))
        self.enabled_ai = bool(cfg.get("ai_reviews", True))

    # --- labelling (free) -------------------------------------------------------------
    def label_new(self, bars_by_symbol: dict[str, pd.DataFrame], now_ms: int | None = None) -> int:
        now_ms = now_ms or int(time.time() * 1000)
        cols = [d[0] for d in self.db.execute("SELECT * FROM shadow LIMIT 0").description]
        rows = self.db.execute(
            "SELECT * FROM shadow s WHERE eval_ts IS NOT NULL AND direction IS NOT NULL AND ts <= ? "
            "AND NOT EXISTS (SELECT 1 FROM decision_reviews d WHERE d.shadow_id = s.id)",
            (now_ms - int(self.wait_h * HOUR),)).fetchall()
        n = 0
        for r in rows:
            row = dict(zip(cols, r))
            sign = 1 if row["direction"] == "long" else -1
            bars = bars_by_symbol.get(row["symbol"])
            m4, m24 = _move(bars, row["ts"], row["price"], sign, 4), _move(bars, row["ts"], row["price"], sign, 24)
            stages = stages_of(row) or ["unreviewed"]
            for stage in stages:
                call = STAGES.get(stage, ("", "skip"))[1]
                verdict, eff = label(call, row["filled"], row["r_net"])
                if stage == "unreviewed":
                    verdict, eff = "no_decision", 0.0
                clear = verdict == "wrong" and stage in AI_STAGES and (
                    (call == "skip" and (row["r_net"] or 0) >= MISS_R) or (call == "take" and (row["r_net"] or 0) <= LOSS_R))
                self.db.execute(
                    "INSERT OR IGNORE INTO decision_reviews (shadow_id, stage, ts, symbol, playbook, direction, call, filled, "
                    "r_net, r_effect, verdict, move_4h_pct, move_24h_pct, mfe_r, mae_r, exit_reason, detail, clear_mistake, "
                    "reviewed_ts) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (row["id"], stage, row["ts"], row["symbol"], row["playbook"], row["direction"], call, row["filled"],
                     row["r_net"], eff, verdict, m4, m24, row["mfe_r"], row["mae_r"], row["exit_reason"],
                     json.dumps({"filter": row.get("filter"), "challenger": row.get("challenger"),
                                 "brief_id": row.get("brief_id"), "price": row["price"], "stop": row["stop"],
                                 "limit": row["limit_price"], "tp1": row["tp1"], "max_hold_h": row["max_hold_h"]}),
                     int(clear), now_ms))
                n += 1
        self.db.commit()
        return n

    # --- written reviews of clear AI mistakes (capped) ---------------------------------------
    def due_for_ai(self, now_ms: int | None = None) -> list[dict]:
        if not self.enabled_ai:
            return []
        now_ms = now_ms or int(time.time() * 1000)
        day0 = now_ms - now_ms % 86_400_000
        done = self.db.execute("SELECT COUNT(*) FROM decision_reviews WHERE ai_review IS NOT NULL AND "
                               "json_extract(ai_review, '$.at') >= ?", (day0,)).fetchone()[0]
        left = max(0, self.max_ai - done)
        if not left:
            return []
        cols = [d[0] for d in self.db.execute("SELECT * FROM decision_reviews LIMIT 0").description]
        rows = self.db.execute("SELECT * FROM decision_reviews WHERE clear_mistake=1 AND ai_review IS NULL "
                               "ORDER BY ABS(r_net) DESC, ts DESC LIMIT ?", (left,)).fetchall()
        return [dict(zip(cols, r)) for r in rows]

    def case(self, rv: dict, ai_db: sqlite3.Connection | None) -> dict:
        """Everything the reviewer model needs: the call, the reasoning behind it, the brief, and what happened."""
        d = json.loads(rv["detail"] or "{}")
        brief = None
        if d.get("brief_id"):
            b = self.db.execute("SELECT brief FROM briefs WHERE id=?", (d["brief_id"],)).fetchone()
            if b:
                brief = json.loads(b[0])
                for k in ("unavailable", "time_utc", "why_flagged"):
                    brief.pop(k, None)
        reasoning = []
        if ai_db is not None:
            coin = rv["symbol"].split("/")[0]
            for a in ai_db.execute("SELECT agent, verdict, detail FROM ai_decisions WHERE coin=? AND ts BETWEEN ? AND ? "
                                   "AND agent IN ('analyst','challenger') ORDER BY ts", (coin, rv["ts"] - 5 * 60_000, rv["ts"] + 30 * 60_000)):
                det = json.loads(a[2] or "{}")
                reasoning.append({"agent": a[0], "verdict": a[1], "reasons": det.get("reasons"),
                                  "objections": det.get("objections"), "chart_read": det.get("chart_read"),
                                  "key_variables": det.get("key_variables")})
        return {"call": STAGES.get(rv["stage"], (rv["stage"],))[0], "decision": rv["call"], "coin": rv["symbol"].split("/")[0],
                "setup": rv["playbook"], "direction": rv["direction"], "signal_time_utc": time.strftime("%Y-%m-%d %H:%M", time.gmtime(rv["ts"] / 1000)),
                "plan": {k: d.get(k) for k in ("limit", "stop", "tp1", "max_hold_h")}, "blocked_by": d.get("filter"),
                "reasoning_at_the_time": reasoning, "brief_at_the_time": brief,
                "outcome": {"would_have_filled": bool(rv["filled"]), "result_r_net_of_costs": rv["r_net"], "exit": rv["exit_reason"],
                            "best_r_while_open": rv["mfe_r"], "worst_r_while_open": rv["mae_r"],
                            "move_after_4h_pct_in_trade_direction": rv["move_4h_pct"], "move_after_24h_pct": rv["move_24h_pct"]}}

    def store_ai(self, review_id: int, review: dict, lesson_id: int | None, now_ms: int | None = None):
        review = {**review, "at": now_ms or int(time.time() * 1000)}
        self.db.execute("UPDATE decision_reviews SET ai_review=?, lesson_id=? WHERE id=?", (json.dumps(review), lesson_id, review_id))
        self.db.commit()

    # --- summaries ---------------------------------------------------------------------
    def summary(self, since_ms: int = 0) -> dict:
        """Right/wrong and R saved/cost per stage, plus per setup and coin for AI calls (used by the strategist)."""
        def grp(by: str, where: str = "1=1"):
            q = (f"SELECT {by} k, COUNT(*) n, SUM(verdict='right') right_, SUM(verdict='wrong') wrong, "
                 f"SUM(verdict='no_difference') nodiff, ROUND(SUM(r_effect), 2) r FROM decision_reviews "
                 f"WHERE ts >= ? AND stage != 'unreviewed' AND {where} GROUP BY {by}")
            return {r[0]: {"reviewed": r[1], "right": r[2] or 0, "wrong": r[3] or 0, "no_difference": r[4] or 0, "r_net_effect": r[5] or 0}
                    for r in self.db.execute(q, (since_ms,))}
        ai = "stage IN ('ai_veto','challenger_block','ai_approve')"
        return {"by_stage": grp("stage"), "ai_by_setup": grp("playbook || ' ' || stage", ai),
                "ai_by_coin": grp("substr(symbol, 1, instr(symbol, '/') - 1) || ' ' || stage", ai)}


ANALYST_STAGES = ("ai_veto", "ai_approve")


def trial_verdict(db, start_ms: int, n: int = 10, baseline_n: int = 30) -> dict | None:
    """Judge a lesson on trial: the analyst's next `n` reviewed calls after `start_ms` against its last
    `baseline_n` before it. None until n calls have been reviewed. Keep unless accuracy got worse."""
    q = ("SELECT verdict FROM decision_reviews WHERE stage IN ('ai_veto','ai_approve') AND verdict IN ('right','wrong') "
         "AND ts {} ? ORDER BY ts {} LIMIT ?")
    after = [r[0] for r in db.execute(q.format(">=", "ASC"), (start_ms, n))]
    if len(after) < n:
        return {"done": False, "calls": len(after)}
    before = [r[0] for r in db.execute(q.format("<", "DESC"), (start_ms, baseline_n))]
    a = sum(v == "right" for v in after) / n
    b = sum(v == "right" for v in before) / len(before) if len(before) >= 5 else 0.5
    return {"done": True, "calls": n, "after_pct": round(100 * a), "before_pct": round(100 * b),
            "before_calls": len(before), "keep": a >= b}

