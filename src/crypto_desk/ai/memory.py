"""Learning memory: every AI decision (with its chart and reasoning), trade reviews, lessons, and accuracy.

- decisions: what each agent said, the price at the time, and later the price N days on, so we can score
  whether a veto / approval / stop-tightening / exit was actually right.
- lessons: written by the Post-Trade Reviewer as PROPOSED. Only lessons the owner approves are fed back into the
  analyst's prompt. Rule changes are never applied automatically.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_decisions (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, account TEXT, coin TEXT,
    agent TEXT, kind TEXT, verdict TEXT, price REAL, detail TEXT, chart_path TEXT,
    eval_ts INTEGER, price_after REAL, move_pct REAL, correct INTEGER);
CREATE TABLE IF NOT EXISTS lessons (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, account TEXT, text TEXT,
    rule_change TEXT, status TEXT, source TEXT);
CREATE TABLE IF NOT EXISTS reviews (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, account TEXT, coin TEXT,
    trade TEXT, review TEXT);
"""


class Memory:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path))
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)
        cols = [r[1] for r in self.db.execute("PRAGMA table_info(lessons)")]
        if "approved_ts" not in cols:
            self.db.execute("ALTER TABLE lessons ADD COLUMN approved_ts INTEGER")
            self.db.commit()

    # --- decisions ------------------------------------------------------------
    def record(self, account: str, coin: str, agent: str, kind: str, verdict: str, price: float, detail: dict,
               chart_path: str | None = None, ts: int | None = None) -> int:
        cur = self.db.execute(
            "INSERT INTO ai_decisions (ts, account, coin, agent, kind, verdict, price, detail, chart_path) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (ts if ts is not None else int(time.time() * 1000), account, coin, agent, kind, verdict, price, json.dumps(detail, default=str),
             chart_path))
        self.db.commit()
        return cur.lastrowid

    def evaluate(self, now_ms: int, price_of: dict[str, float], days: float = 7, threshold: float = 0.02) -> int:
        """Score decisions that are `days` old. A buy approval is right if price rose; a veto, exit or tighter stop
        is right if price fell or failed to gain more than `threshold`."""
        due = self.db.execute("SELECT * FROM ai_decisions WHERE eval_ts IS NULL AND ts <= ?",
                              (now_ms - int(days * 86_400_000),)).fetchall()
        n = 0
        for d in due:
            p = price_of.get(d["coin"])
            if not p or not d["price"]:
                continue
            move = p / d["price"] - 1
            if "short" in (d["kind"] or ""):     # for a short idea, "right" means price went down
                move = -move
            v = d["verdict"]
            if v in ("approve",):
                correct = move > 0
            elif v in ("veto", "exit", "tighten_stop", "block_buys"):
                correct = move < threshold
            else:   # hold / none: no claim made
                correct = None
            self.db.execute("UPDATE ai_decisions SET eval_ts=?, price_after=?, move_pct=?, correct=? WHERE id=?",
                            (now_ms, p, round(move * 100, 2), None if correct is None else int(correct), d["id"]))
            n += 1
        self.db.commit()
        return n

    def accuracy(self, account: str | None = None) -> dict:
        q = "SELECT agent, verdict, COUNT(*), SUM(correct) FROM ai_decisions WHERE correct IS NOT NULL"
        args = []
        if account:
            q, args = q + " AND account=?", [account]
        rows = self.db.execute(q + " GROUP BY agent, verdict", args).fetchall()
        return {f"{a}:{v}": {"scored": n, "right": int(r or 0), "pct": round(100 * (r or 0) / n)} for a, v, n, r in rows}

    def recent(self, account: str, limit: int = 5) -> list[dict]:
        return [dict(r) for r in self.db.execute(
            "SELECT ts, coin, agent, kind, verdict, move_pct, correct, detail FROM ai_decisions WHERE account=? "
            "ORDER BY id DESC LIMIT ?", (account, limit))]

    # --- reviews and lessons -------------------------------------------------------
    def add_review(self, account: str, coin: str, trade: dict, review: dict):
        self.db.execute("INSERT INTO reviews (ts, account, coin, trade, review) VALUES (?,?,?,?,?)",
                        (int(time.time() * 1000), account, coin, json.dumps(trade, default=str), json.dumps(review)))
        if review.get("lesson"):
            self.db.execute("INSERT INTO lessons (ts, account, text, rule_change, status, source) VALUES (?,?,?,?,?,?)",
                            (int(time.time() * 1000), account, review["lesson"], review.get("rule_change") or "",
                             "proposed", f"{coin} trade review"))
        self.db.commit()

    def add_lesson(self, account: str, text: str, source: str, rule_change: str = "") -> int:
        cur = self.db.execute("INSERT INTO lessons (ts, account, text, rule_change, status, source) VALUES (?,?,?,?,?,?)",
                              (int(time.time() * 1000), account, text, rule_change, "proposed", source))
        self.db.commit()
        return cur.lastrowid

    def lessons(self, status: str | None = None) -> list[dict]:
        q, a = "SELECT * FROM lessons", []
        if status:
            q, a = q + " WHERE status=?", [status]
        return [dict(r) for r in self.db.execute(q + " ORDER BY id", a)]

    def set_lesson(self, lesson_id: int, status: str) -> bool:
        if status == "approved":   # a trial that is kept keeps its start time
            cur = self.db.execute("UPDATE lessons SET status=?, approved_ts=COALESCE(CASE WHEN status='trial' THEN approved_ts END, ?) "
                                  "WHERE id=?", (status, int(time.time() * 1000), lesson_id))
        elif status == "trial":
            cur = self.db.execute("UPDATE lessons SET status=?, approved_ts=? WHERE id=?", (status, int(time.time() * 1000), lesson_id))
        else:
            cur = self.db.execute("UPDATE lessons SET status=? WHERE id=?", (status, lesson_id))
        self.db.commit()
        return cur.rowcount == 1

    def approved_lessons_text(self, limit: int = 20) -> str:
        rows = [r for r in self.lessons() if r["status"] in ("approved", "trial")][-limit:]
        return "\n".join(f"- {r['text']}" + (" (on trial)" if r["status"] == "trial" else "") for r in rows) \
            or "(no approved lessons yet)"

    def accuracy_text(self, account: str) -> str:
        acc = self.accuracy(account)
        if not acc:
            return "(no scored decisions yet)"
        return "; ".join(f"{k}: {v['right']}/{v['scored']} right" for k, v in acc.items())

    def lesson_effect(self, account: str | None = None, window_days: int = 30) -> list[dict]:
        """For each approved lesson: the analyst's scored hit rate in the window before vs after approval."""
        out = []
        for l in self.lessons("approved"):
            t = l.get("approved_ts")
            if not t:
                continue
            w = window_days * 86_400_000
            q = "SELECT COUNT(*), SUM(correct) FROM ai_decisions WHERE agent='analyst' AND correct IS NOT NULL AND ts>=? AND ts<?"
            a = [] if account is None else [account]
            if account:
                q += " AND account=?"
            b = self.db.execute(q, (t - w, t, *a)).fetchone()
            af = self.db.execute(q, (t, t + w, *a)).fetchone()
            out.append({"id": l["id"], "text": l["text"],
                        "before": {"n": b[0], "hit_pct": round(100 * (b[1] or 0) / b[0]) if b[0] else None},
                        "after": {"n": af[0], "hit_pct": round(100 * (af[1] or 0) / af[0]) if af[0] else None}})
        return out
