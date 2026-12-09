"""Milestone 5: trade journal (SQLite). Stores the full decision record per trade."""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from .simulator import Account, Fill, Position

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    name TEXT PRIMARY KEY, profile TEXT, balance REAL, peak_equity REAL,
    day_key TEXT, day_start_equity REAL, week_key TEXT, week_start_equity REAL,
    halted INTEGER, halt_reason TEXT, updated_ts INTEGER);
CREATE TABLE IF NOT EXISTS decisions (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, account TEXT, symbol TEXT, playbook TEXT,
    direction TEXT, outcome TEXT,            -- opened | rejected_<stage> | skipped
    setup TEXT, analyst TEXT, challenger TEXT, checker TEXT, risk TEXT, news TEXT, trade_id INTEGER);
CREATE TABLE IF NOT EXISTS trades (
    id INTEGER PRIMARY KEY AUTOINCREMENT, account TEXT, symbol TEXT, side TEXT, playbook TEXT,
    qty REAL, leverage REAL, entry REAL, stop REAL, target REAL, liq REAL, margin REAL,
    entry_fee REAL, exit_fee REAL, funding REAL, exit_price REAL, gross_pnl REAL, net_pnl REAL,
    status TEXT, exit_reason TEXT, opened_ts INTEGER, closed_ts INTEGER, decision_id INTEGER,
    position TEXT, review TEXT);
CREATE TABLE IF NOT EXISTS equity (ts INTEGER, account TEXT, equity REAL, balance REAL, open_positions INTEGER);
CREATE TABLE IF NOT EXISTS events (ts INTEGER, account TEXT, kind TEXT, detail TEXT);
CREATE TABLE IF NOT EXISTS agent_usage (ts INTEGER, agent TEXT, model TEXT, input_tokens INTEGER,
    output_tokens INTEGER, cache_read_tokens INTEGER, cache_write_tokens INTEGER, cost_usd REAL);
CREATE INDEX IF NOT EXISTS ix_trades_status ON trades(account, status);
CREATE INDEX IF NOT EXISTS ix_equity ON equity(account, ts);
"""


def _j(x) -> str | None:
    return None if x is None else json.dumps(x, default=str)


class Journal:
    def __init__(self, path: str | Path):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    def _ins(self, table: str, row: dict) -> int:
        cols = ",".join(row)
        cur = self.db.execute(f"INSERT INTO {table} ({cols}) VALUES ({','.join('?' * len(row))})", list(row.values()))
        self.db.commit()
        return cur.lastrowid

    # --- accounts ----------------------------------------------------------
    def save_account(self, acct: Account, profile: str):
        self.db.execute(
            "INSERT OR REPLACE INTO accounts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
            (acct.name, profile, acct.balance, acct.peak_equity, acct.day_key, acct.day_start_equity,
             acct.week_key, acct.week_start_equity, int(acct.halted), acct.halt_reason, int(time.time() * 1000)))
        for p in acct.positions:
            if p.trade_id:
                self.db.execute("UPDATE trades SET funding=?, position=? WHERE id=?", (p.funding, _j(p.to_dict()), p.trade_id))
        self.db.commit()

    def load_account(self, name: str, starting_balance: float) -> Account:
        r = self.db.execute("SELECT * FROM accounts WHERE name=?", (name,)).fetchone()
        if not r:
            return Account(name=name, balance=starting_balance, peak_equity=starting_balance)
        acct = Account(name=name, balance=r["balance"], peak_equity=r["peak_equity"], day_key=r["day_key"],
                       day_start_equity=r["day_start_equity"], week_key=r["week_key"],
                       week_start_equity=r["week_start_equity"], halted=bool(r["halted"]), halt_reason=r["halt_reason"])
        for t in self.db.execute("SELECT id, position FROM trades WHERE account=? AND status='open'", (name,)):
            d = json.loads(t["position"])
            d["trade_id"] = t["id"]
            acct.positions.append(Position(**d))
        return acct

    def reset_halt(self, name: str):
        self.db.execute("UPDATE accounts SET halted=0, halt_reason='', peak_equity=balance WHERE name=?", (name,))
        self.db.commit()

    # --- decisions & trades -------------------------------------------------
    def log_decision(self, account: str, setup: dict, outcome: str, analyst=None, challenger=None, checker=None,
                     risk=None, news=None, trade_id=None) -> int:
        return self._ins("decisions", dict(
            ts=int(time.time() * 1000), account=account, symbol=setup.get("symbol"), playbook=setup.get("playbook"),
            direction=setup.get("direction"), outcome=outcome, setup=_j(setup), analyst=_j(analyst),
            challenger=_j(challenger), checker=_j(checker), risk=_j(risk), news=_j(news), trade_id=trade_id))

    def open_trade(self, pos: Position, playbook: str, decision_id: int | None) -> int:
        tid = self._ins("trades", dict(
            account=pos.account, symbol=pos.symbol, side=pos.side, playbook=playbook, qty=pos.qty,
            leverage=pos.leverage, entry=pos.entry, stop=pos.stop, target=pos.target, liq=pos.liq,
            margin=pos.margin, entry_fee=pos.entry_fee, funding=0.0, status="open", opened_ts=pos.opened_ts,
            decision_id=decision_id, position=None))
        pos.trade_id = tid
        self.db.execute("UPDATE trades SET position=? WHERE id=?", (_j(pos.to_dict()), tid))
        if decision_id:
            self.db.execute("UPDATE decisions SET trade_id=? WHERE id=?", (tid, decision_id))
        self.db.commit()
        return tid

    def close_trade(self, f: Fill):
        p = f.position
        self.db.execute(
            "UPDATE trades SET status='closed', exit_price=?, exit_fee=?, funding=?, gross_pnl=?, net_pnl=?, "
            "exit_reason=?, closed_ts=? WHERE id=?",
            (f.exit_price, f.exit_fee, p.funding, f.gross_pnl, f.net_pnl, f.reason, f.ts, p.trade_id))
        self.db.commit()

    def set_review(self, trade_id: int, review: dict):
        self.db.execute("UPDATE trades SET review=? WHERE id=?", (_j(review), trade_id))
        self.db.commit()

    def log_equity(self, account: str, equity: float, balance: float, n_open: int):
        self._ins("equity", dict(ts=int(time.time() * 1000), account=account, equity=equity, balance=balance,
                                 open_positions=n_open))

    def log_event(self, account: str, kind: str, detail: str):
        self._ins("events", dict(ts=int(time.time() * 1000), account=account, kind=kind, detail=detail))

    # --- queries ------------------------------------------------------------
    def trades(self, account: str | None = None, status: str | None = None) -> list[dict]:
        q, a = "SELECT * FROM trades WHERE 1=1", []
        if account:
            q, a = q + " AND account=?", a + [account]
        if status:
            q, a = q + " AND status=?", a + [status]
        return [dict(r) for r in self.db.execute(q + " ORDER BY id", a)]

    def decisions(self, limit: int = 200) -> list[dict]:
        return [dict(r) for r in self.db.execute("SELECT * FROM decisions ORDER BY id DESC LIMIT ?", (limit,))]
