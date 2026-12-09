"""Learning loop: score everything the desk does once the outcome is known, and roll it up once a day.

- News: did headlines move price as much as their 0-10 score said, and in the direction expected? (calibration)
- Levels: did the support/resistance the level reader handed the AI actually hold over the next 24h? (by strength)
- Close calls: near-miss setups and what price did next.
- Decisions: every take/skip call (decision_review.py), and the AI's own scored calls (approvals, vetoes, manager
  exits and tightened stops, scored by ai/memory.py).

The daily roll-up (data/learning.json) is what the dashboard shows and what the weekly strategist reads.
Nothing here changes trading by itself.
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

import pandas as pd

HOUR = 3_600_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS news_outcomes (key TEXT PRIMARY KEY, ts INTEGER, title TEXT, severity INTEGER,
    direction TEXT, coin TEXT, move_4h_pct REAL, move_24h_pct REAL, abs_move_24h_pct REAL, direction_right INTEGER);
CREATE TABLE IF NOT EXISTS level_outcomes (brief_id INTEGER, side TEXT, price REAL, strength INTEGER, ts INTEGER,
    coin TEXT, touched INTEGER, held INTEGER, PRIMARY KEY (brief_id, side));
"""
SYM = "{}/USDC:USDC"


def _close_after(bars: pd.DataFrame, ts: int, hours: float) -> float | None:
    t = ts + hours * HOUR
    if bars is None or not len(bars) or int(bars["ts"].iloc[-1]) < t - 900_000:
        return None
    a = bars[bars["ts"] >= t - 900_000]
    return float(a["close"].iloc[0]) if len(a) else None


class Learner:
    def __init__(self, db: sqlite3.Connection, root: Path):
        self.db, self.root = db, Path(root)
        self.db.executescript(SCHEMA)

    # --- news calibration --------------------------------------------------------------
    def score_news(self, items: list[dict], bars_by_symbol: dict[str, pd.DataFrame], now_ms: int) -> int:
        n = 0
        for x in items:
            ts = x.get("scored_ts") or x.get("ts")
            if not ts or now_ms - ts < 24 * HOUR or (x.get("severity") or 0) < 2:
                continue
            coins = [c for c in (x.get("coins") or []) if c != "ALL"] or ["BTC"]
            for coin in coins[:3]:
                key = f"{x.get('title', '')[:120]}|{coin}"
                if self.db.execute("SELECT 1 FROM news_outcomes WHERE key=?", (key,)).fetchone():
                    continue
                bars = bars_by_symbol.get(SYM.format(coin))
                p0 = _close_after(bars, ts, 0)
                p4, p24 = _close_after(bars, ts, 4), _close_after(bars, ts, 24)
                if not p0 or p24 is None:
                    continue
                m4 = round((p4 / p0 - 1) * 100, 2) if p4 else None
                m24 = round((p24 / p0 - 1) * 100, 2)
                d = x.get("direction")
                right = None if d not in ("positive", "negative") else int((m24 > 0) == (d == "positive"))
                self.db.execute("INSERT OR IGNORE INTO news_outcomes VALUES (?,?,?,?,?,?,?,?,?,?)",
                                (key, ts, x.get("title"), int(x.get("severity") or 0), d, coin, m4, m24, abs(m24), right))
                n += 1
        self.db.commit()
        return n

    def news_calibration(self, since_ms: int = 0) -> list[dict]:
        q = ("SELECT CASE WHEN severity >= 6 THEN '6+' WHEN severity >= 4 THEN '4-5' ELSE '2-3' END b, COUNT(*), "
             "ROUND(AVG(abs_move_24h_pct), 2), ROUND(100.0 * AVG(direction_right), 0) FROM news_outcomes WHERE ts >= ? GROUP BY b ORDER BY b")
        return [{"severity": r[0], "n": r[1], "avg_abs_move_24h_pct": r[2], "direction_right_pct": r[3]}
                for r in self.db.execute(q, (since_ms,))]

    # --- did the levels hold? ---------------------------------------------------------------
    def score_levels(self, bars_by_symbol: dict[str, pd.DataFrame], now_ms: int) -> int:
        rows = self.db.execute("SELECT b.id, b.ts, b.symbol, b.brief FROM briefs b WHERE b.ts <= ? AND NOT EXISTS "
                               "(SELECT 1 FROM level_outcomes l WHERE l.brief_id = b.id) ORDER BY b.id DESC LIMIT 200",
                               (now_ms - 24 * HOUR,)).fetchall()
        n = 0
        for bid, ts, sym, raw in rows:
            try:
                sr = (json.loads(raw) or {}).get("support_resistance") or {}
            except ValueError:
                continue
            bars = bars_by_symbol.get(sym)
            atr = sr.get("atr_1h")
            if bars is None or not atr:
                self.db.execute("INSERT OR IGNORE INTO level_outcomes VALUES (?,?,?,?,?,?,?,?)", (bid, "none", None, None, ts, sym, None, None))
                continue
            w = bars[(bars["ts"] > ts) & (bars["ts"] <= ts + 24 * HOUR)]
            if len(w) < 90:
                continue
            for side, key in (("support", "support"), ("resistance", "resistance")):
                lv = (sr.get(key) or [None])[0]
                if not lv:
                    continue
                p = float(lv["price"])
                if side == "support":
                    touched = bool((w["low"] <= p + 0.1 * atr).any())
                    broke = bool((w["close"] < p - 0.25 * atr).any())
                else:
                    touched = bool((w["high"] >= p - 0.1 * atr).any())
                    broke = bool((w["close"] > p + 0.25 * atr).any())
                self.db.execute("INSERT OR IGNORE INTO level_outcomes VALUES (?,?,?,?,?,?,?,?)",
                                (bid, side, p, lv.get("strength"), ts, sym, int(touched), None if not touched else int(not broke)))
                n += 1
        self.db.commit()
        return n

    def level_reliability(self, since_ms: int = 0) -> list[dict]:
        q = ("SELECT strength, COUNT(*), SUM(touched), SUM(held) FROM level_outcomes WHERE side != 'none' AND ts >= ? "
             "GROUP BY strength ORDER BY strength")
        return [{"strength": r[0], "levels": r[1], "touched": r[2] or 0, "held": r[3] or 0,
                 "hold_rate_pct": round(100 * (r[3] or 0) / r[2]) if r[2] else None} for r in self.db.execute(q, (since_ms,))]

    # --- daily roll-up ----------------------------------------------------------------------
    def rollup(self, now_ms: int, ai_memory=None, close_calls: list[dict] | None = None) -> dict:
        from .decision_review import DecisionReviewer
        dr = DecisionReviewer(self.db)
        wk, mo = now_ms - 7 * 86_400_000, now_ms - 30 * 86_400_000
        regime = {}
        try:
            for stage, sess, vol, verdict, r in self.db.execute(
                    "SELECT d.stage, json_extract(b.brief, '$.session'), json_extract(b.brief, '$.volatility.label'), d.verdict, d.r_effect "
                    "FROM decision_reviews d JOIN shadow s ON s.id = d.shadow_id LEFT JOIN briefs b ON b.id = s.brief_id "
                    "WHERE d.ts >= ? AND d.stage IN ('ai_veto','ai_approve','challenger_block')", (mo,)):
                k = f"{stage} | {sess or '?'} | vol {vol or '?'}"
                g = regime.setdefault(k, {"reviewed": 0, "right": 0, "wrong": 0, "r_net_effect": 0.0})
                g["reviewed"] += 1
                g["right"] += verdict == "right"
                g["wrong"] += verdict == "wrong"
                g["r_net_effect"] = round(g["r_net_effect"] + (r or 0), 2)
        except sqlite3.Error:
            pass
        cc = close_calls or []
        done = [c for c in cc if (c.get("after") or {}).get("complete")]
        out = {"updated": now_ms,
               "decisions_7d": dr.summary(wk), "decisions_30d": dr.summary(mo), "ai_by_regime_30d": regime,
               "ai_accuracy": ai_memory.accuracy() if ai_memory else {},
               "news_calibration_30d": self.news_calibration(mo), "levels_30d": self.level_reliability(mo),
               "close_calls_7d": {"n": len(cc), "scored": len(done),
                                  "would_have_worked": sum(1 for c in done if c["after"]["best_pct"] > c["after"]["worst_pct"])},
               "pending_reviews": self.db.execute("SELECT COUNT(*) FROM shadow s WHERE NOT EXISTS (SELECT 1 FROM decision_reviews d "
                                                  "WHERE d.shadow_id = s.id)").fetchone()[0]}
        p = self.root / "data" / "learning.json"
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(json.dumps(out, indent=1, default=str))
        return out


def load(root: Path) -> dict:
    try:
        return json.loads((Path(root) / "data" / "learning.json").read_text())
    except (OSError, ValueError):
        return {}


def as_lists(df: pd.DataFrame) -> list[list]:
    return df[["ts", "open", "high", "low", "close", "volume"]].values.tolist()
