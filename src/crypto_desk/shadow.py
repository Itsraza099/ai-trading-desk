"""Shadow scoring: every setup the scanner sees is recorded with its would-be trade plan and later replayed
against what price actually did (same simulator, same fees, same exits), whether or not anything traded.

That gives the "would it have worked?" answer for setups blocked by the risk layer, stand-aside, filters and
AI vetoes, so the AI's calls and the setups themselves can be judged on many more samples than real trades.
"""
from __future__ import annotations

import json
import sqlite3
import time

import pandas as pd

from .simulator import Account, PaperExchange

BAR = 900_000
SCHEMA = """
CREATE TABLE IF NOT EXISTS shadow (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, symbol TEXT, playbook TEXT,
    direction TEXT, price REAL, limit_price REAL, stop REAL, tp1 REAL, trail_atr REAL, trail_mult REAL,
    max_hold_h REAL, status TEXT, ai_verdict TEXT, challenger TEXT, filter TEXT, reasons TEXT, brief_id INTEGER,
    eval_ts INTEGER, filled INTEGER, r_net REAL, exit_reason TEXT, mfe_r REAL, mae_r REAL,
    UNIQUE(ts, symbol, playbook, direction));
"""


class Shadow:
    def __init__(self, db: sqlite3.Connection, maker=0.00015, taker=0.00045, slippage_bps=3.0):
        self.db = db
        self.db.executescript(SCHEMA)
        if "target" not in [r[1] for r in self.db.execute("PRAGMA table_info(shadow)")]:
            self.db.execute("ALTER TABLE shadow ADD COLUMN target REAL")     # fixed target (Range account)
            self.db.commit()
        self.fees = (maker, taker, slippage_bps)

    def record(self, sd: dict, plan, status: str) -> int | None:
        if plan is None:
            return None
        cur = self.db.execute(
            "INSERT OR IGNORE INTO shadow (ts, symbol, playbook, direction, price, limit_price, stop, tp1, trail_atr, "
            "trail_mult, max_hold_h, status, reasons, target) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (sd["ts"], sd["symbol"], sd["playbook"], sd["direction"], sd["features"]["price"],
             plan.limit_price or plan.entry, plan.stop, plan.tp1, plan.trail_atr, plan.trail_mult, plan.max_hold_h,
             status, json.dumps(sd.get("reasons", [])), plan.target))
        self.db.commit()
        if cur.rowcount:
            return cur.lastrowid
        r = self.db.execute("SELECT id FROM shadow WHERE ts=? AND symbol=? AND playbook=? AND direction=?",
                            (sd["ts"], sd["symbol"], sd["playbook"], sd["direction"])).fetchone()
        return r[0] if r else None

    def annotate(self, sid: int | None, **fields):
        if not sid or not fields:
            return
        cols = ", ".join(f"{k}=?" for k in fields)
        self.db.execute(f"UPDATE shadow SET {cols} WHERE id=?", [*fields.values(), sid])
        self.db.commit()

    # --- scoring ------------------------------------------------------------------
    def replay(self, row: dict, bars: pd.DataFrame) -> dict | None:
        """Replay one would-be trade on the 15m bars after its signal. None = not finished yet."""
        maker, taker, slip = self.fees
        sim = PaperExchange(maker, taker, slip, funding_hours=())
        acct = Account("shadow", 1e12)
        risk = abs(row["limit_price"] - row["stop"])
        if risk <= 0:
            return {"filled": 0, "r_net": 0.0, "exit_reason": "bad_plan", "mfe_r": 0, "mae_r": 0}
        sim.place_limit(acct, row["symbol"], row["direction"], 1.0, 5, row["limit_price"], row["stop"], row.get("target"), 0.01,
                        row["ts"], 1.0, max_hold_h=row["max_hold_h"], trail_mult=row["trail_mult"],
                        trail_atr=row["trail_atr"], tp1=row["tp1"], tp1_frac=0.5)
        sign = 1 if row["direction"] == "long" else -1
        mfe = mae = 0.0
        after = bars[bars["ts"] >= row["ts"]]
        filled = False
        for _, b in after.iterrows():
            fills = sim.on_candle(acct, row["symbol"], b.open, b.high, b.low, b.close, int(b.ts), BAR)
            if sim.filled:
                filled = True
                sim.filled.clear()
            if filled:
                mfe = max(mfe, ((b.high if sign == 1 else b.low) - row["limit_price"]) * sign / risk)
                mae = min(mae, ((b.low if sign == 1 else b.high) - row["limit_price"]) * sign / risk)
            if fills:
                f = fills[0]
                return {"filled": 1, "r_net": round(f.net_pnl / risk, 3), "exit_reason": f.reason,
                        "mfe_r": round(mfe, 2), "mae_r": round(mae, 2)}
            if not filled and not acct.orders:
                return {"filled": 0, "r_net": 0.0, "exit_reason": "unfilled", "mfe_r": 0, "mae_r": 0}
        return None

    def evaluate(self, bars_by_symbol: dict[str, pd.DataFrame], now_ms: int | None = None) -> int:
        now_ms = now_ms or int(time.time() * 1000)
        rows = self.db.execute("SELECT * FROM shadow WHERE eval_ts IS NULL AND direction IS NOT NULL").fetchall()
        cols = [d[0] for d in self.db.execute("SELECT * FROM shadow LIMIT 0").description]
        n = 0
        for r in rows:
            row = dict(zip(cols, r))
            bars = bars_by_symbol.get(row["symbol"])
            if bars is None or not len(bars):
                continue
            res = self.replay(row, bars)
            if res is None:
                if now_ms - row["ts"] > (row["max_hold_h"] + 3) * 3_600_000:   # history no longer covers it
                    res = {"filled": None, "r_net": None, "exit_reason": "no_data", "mfe_r": None, "mae_r": None}
                else:
                    continue
            self.annotate(row["id"], eval_ts=now_ms, **res)
            n += 1
        return n

    def stats(self, since_ms: int = 0) -> list[dict]:
        q = """SELECT playbook, status, COALESCE(ai_verdict,'-') ai, COUNT(*) n, SUM(filled) filled,
                      SUM(CASE WHEN r_net > 0 THEN 1 ELSE 0 END) wins, AVG(CASE WHEN filled=1 THEN r_net END) avg_r
               FROM shadow WHERE eval_ts IS NOT NULL AND ts >= ? GROUP BY playbook, status, ai"""
        return [dict(zip(("playbook", "status", "ai", "n", "filled", "wins", "avg_r"), r))
                for r in self.db.execute(q, (since_ms,))]

    def setup_record(self, playbook: str, since_ms: int = 0) -> dict:
        r = self.db.execute("SELECT COUNT(*), SUM(CASE WHEN r_net>0 THEN 1 ELSE 0 END), AVG(r_net) FROM shadow "
                            "WHERE playbook=? AND filled=1 AND ts>=?", (playbook, since_ms)).fetchone()
        return {"n": r[0] or 0, "win_rate": round(100 * (r[1] or 0) / r[0], 1) if r[0] else None,
                "avg_r": round(r[2], 3) if r[2] is not None else None}
