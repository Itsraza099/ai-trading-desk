"""Read-only data layer for the dashboard. Opens every SQLite file with mode=ro; never writes, never reads .env."""
from __future__ import annotations

import json
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path

HOUR = 3_600_000
DAY = 86_400_000

# Fixed identity per account, used everywhere (cards, curves, legends).
ACCOUNTS = {
    "id_plain":    {"label": "Intraday · rules", "group": "intraday", "color": "#8a9bb0",
                    "about": "Flush (BTC) + 4h breakout (all coins), every 15 min, rules only (control)"},
    "id_ai":       {"label": "Intraday · AI", "group": "intraday", "color": "#d6a54a",
                    "about": "Same setups, each reviewed by the AI chart analyst"},
    "id_aggr":     {"label": "Intraday · AI 3%", "group": "intraday", "color": "#c46a8c",
                    "about": "Same setups and same AI verdicts as Intraday · AI, at 3% risk and up to 10x"},
    "id_range":    {"label": "Range (AI) · experimental", "group": "intraday", "color": "#5b9bd5", "experimental": True,
                    "about": "EXPERIMENTAL, separate from the main comparison: AI judges bounces off support/resistance"},
    "main_sma200": {"label": "Daily · 200d", "group": "daily", "color": "#7fa68e",
                    "about": "Benchmark: long above the 200-day average"},
    "fast_sma50":  {"label": "Daily · 50d", "group": "daily", "color": "#c07f63",
                    "about": "Benchmark: long above the 50-day average"},
    "ai_sma200":   {"label": "Daily · 200d + AI", "group": "daily", "color": "#b9ab86",
                    "about": "Benchmark: 200-day rule with AI review and news scout"},
}
INTRADAY = ("id_plain", "id_ai", "id_aggr", "id_range")
INTRADAY_SQL = "('id_plain','id_ai','id_aggr','id_range')"
DAILY_DB = {"main_sma200": "daily.db", "fast_sma50": "daily_sma50.db", "ai_sma200": "daily_ai.db"}
JOBS = {"intraday": ("intraday.db", 900), "daily": ("daily.db", 3600)}


def ro(path: Path) -> sqlite3.Connection | None:
    if not path.exists():
        return None
    db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
    db.row_factory = sqlite3.Row
    return db


def _q(db, sql: str, args=()) -> list[dict]:
    if db is None:
        return []
    try:
        return [dict(r) for r in db.execute(sql, args)]
    except sqlite3.OperationalError:
        return []


def _downsample(points: list, n: int = 400) -> list:
    if len(points) <= n:
        return points
    step = len(points) / n
    return [points[int(i * step)] for i in range(n)] + [points[-1]]


class Data:
    def __init__(self, data_dir: Path, cfg_raw: dict, now_ms: int | None = None):
        self.dir = Path(data_dir)
        self.cfg = cfg_raw
        self._now = now_ms

    def start_balance(self, group: str) -> float:
        """Starting balance per account group, from config (the demo data is seeded at 200)."""
        if (self.dir / "demo_candles.json").exists():
            return 200.0
        sect = self.cfg.get("intraday" if group == "intraday" else "daily", {})
        return float(sect.get("starting_balance", 200))

    @property
    def now(self) -> int:
        return self._now or int(time.time() * 1000)

    def db(self, name: str):
        return ro(self.dir / name)

    # ------------------------------------------------------------------ equity & accounts
    def equity_series(self) -> dict[str, list]:
        out = {}
        idb = self.db("intraday.db")
        for acc in INTRADAY:
            rows = _q(idb, "SELECT ts, equity FROM equity WHERE account=? ORDER BY ts", (acc,))
            if rows:
                out[acc] = _downsample([[r["ts"], round(r["equity"], 4)] for r in rows])
        for acc, f in DAILY_DB.items():
            rows = _q(self.db(f), "SELECT ts, equity, hold_btc FROM equity ORDER BY ts")
            if rows:
                out[acc] = _downsample([[r["ts"], round(r["equity"], 4)] for r in rows])
                if acc == "main_sma200":
                    out["hold_btc"] = _downsample([[r["ts"], round(r["hold_btc"], 4)] for r in rows])
        return out

    def accounts(self) -> list[dict]:
        series = self.equity_series()
        day0 = (self.now // DAY) * DAY
        res = []
        idb = self.db("intraday.db")
        acc_rows = {r["name"]: r for r in _q(idb, "SELECT * FROM accounts")}
        for acc, meta in ACCOUNTS.items():
            s = series.get(acc, [])
            start = self.start_balance(meta["group"])
            eq = s[-1][1] if s else start
            prior = [v for t, v in s if t < day0]
            today_base = prior[-1] if prior else (s[0][1] if s else start)
            item = {"id": acc, **meta, "equity": round(eq, 2), "start": start,
                    "pnl": round(eq - start, 2), "pnl_pct": round((eq / start - 1) * 100, 2),
                    "today": round(eq - today_base, 2), "spark": [v for _, v in s[-96:]],
                    "positions": [], "orders": 0, "halted": False, "halt_reason": "", "trades": 0, "since": s[0][0] if s else None}
            if meta["group"] == "intraday":
                a = acc_rows.get(acc) or {}
                item["halted"], item["halt_reason"] = bool(a.get("halted")), a.get("halt_reason") or ""
                for t in _q(idb, "SELECT * FROM trades WHERE account=? AND status='open'", (acc,)):
                    p = json.loads(t["position"] or "{}")
                    item["positions"].append({"coin": t["symbol"].split("/")[0], "side": t["side"], "qty": t["qty"],
                                              "entry": t["entry"], "stop": p.get("stop", t["stop"]), "tp1": p.get("tp1"),
                                              "lev": t["leverage"], "opened": t["opened_ts"], "setup": t["playbook"],
                                              "target": t["target"]})
                kv = _q(idb, "SELECT v FROM kv WHERE k=?", (f"orders:{acc}",))
                ol = json.loads(kv[0]["v"]) if kv else []
                item["orders"] = len(ol)
                item["order_list"] = [{"coin": o["symbol"].split("/")[0], "side": o["side"], "qty": o["qty"], "price": o["price"],
                                       "stop": o["stop"], "tp1": o.get("tp1"), "target": o.get("target"), "setup": o.get("playbook"),
                                       "placed": o.get("placed_ts"), "expires": o.get("expires_ts")} for o in ol]
                item["trades"] = (_q(idb, "SELECT COUNT(*) n FROM trades WHERE account=? AND status='closed'", (acc,))
                                  or [{"n": 0}])[0]["n"]
            else:
                st = _q(self.db(DAILY_DB[acc]), "SELECT v FROM kv WHERE k='state'")
                if st:
                    state = json.loads(st[0]["v"])
                    item["halted"], item["halt_reason"] = state.get("halted", False), state.get("halt_reason", "")
                    for coin, sl in (state.get("sleeves") or {}).items():
                        if sl.get("pos"):
                            item["positions"].append({"coin": coin, "side": "long" if sl["pos"] > 0 else "short",
                                                      "qty": sl["qty"], "entry": sl["entry"], "stop": sl["stop"],
                                                      "tp1": None, "lev": None, "opened": sl.get("opened")})
                item["trades"] = (_q(self.db(DAILY_DB[acc]), "SELECT COUNT(*) n FROM trades") or [{"n": 0}])[0]["n"]
            res.append(item)
        return res

    # ------------------------------------------------------------------ status
    def heartbeat(self) -> list[dict]:
        out = []
        for job, (f, interval) in JOBS.items():
            rows = _q(self.db(f), "SELECT MAX(ts) t FROM equity")
            last = rows[0]["t"] if rows and rows[0]["t"] else None
            late = last is None or self.now - last > 1.6 * interval * 1000
            errs = []
            if job == "intraday":
                errs = _q(self.db(f), "SELECT ts, kind, detail FROM events WHERE kind IN ('ai_error','order_failed') "
                                      "AND ts > ? ORDER BY ts DESC LIMIT 5", (self.now - DAY,))
            log = self.dir / "logs" / f"{job}.log"
            tb = 0
            if log.exists():
                try:
                    tail = log.read_text(errors="ignore")[-20000:]
                    tb = tail.count("Traceback")
                except OSError:
                    pass
            out.append({"job": job, "interval_s": interval, "last": last, "next": (last + interval * 1000) if last else None,
                        "status": "idle" if last is None else ("late" if late else "ok"),
                        "errors_24h": len(errs) + tb, "recent_errors": errs})
        return out

    def ai_spend(self) -> dict:
        a = self.cfg.get("ai") or {}
        month = datetime.fromtimestamp(self.now / 1000, timezone.utc).strftime("%Y-%m")
        db = self.db("ai_usage.db")
        rows = _q(db, "SELECT agent, COUNT(*) calls, SUM(cost_usd) usd FROM ai_usage WHERE month=? AND mode='live' "
                      "GROUP BY agent", (month,))
        total = sum(r["usd"] or 0 for r in rows)
        alltime = (_q(db, "SELECT SUM(cost_usd) usd FROM ai_usage WHERE mode='live'") or [{"usd": 0}])[0]["usd"] or 0
        return {"mode": a.get("mode", "stub"), "cap": float(a.get("monthly_cap_usd", 0) or 0), "spent": round(total, 4),
                "all_time": round(alltime, 4), "by_agent": {r["agent"]: {"calls": r["calls"], "usd": round(r["usd"] or 0, 4)}
                                                            for r in rows}}

    def risk(self) -> list[dict]:
        profiles = self.cfg.get("risk_profiles", {})
        accounts = (self.cfg.get("intraday") or {}).get("accounts") or {}
        out = []
        idb = self.db("intraday.db")
        for acc in INTRADAY:
            # each account's own limits (id_aggr runs a looser profile than the other two)
            prof = profiles.get((accounts.get(acc) or {}).get("risk_profile", "intraday_standard"), {})
            a = (_q(idb, "SELECT * FROM accounts WHERE name=?", (acc,)) or [None])[0]
            if not a:
                continue
            eq_rows = _q(idb, "SELECT equity FROM equity WHERE account=? ORDER BY ts DESC LIMIT 1", (acc,))
            eq = eq_rows[0]["equity"] if eq_rows else a["balance"]
            notional = sum(t["qty"] * t["entry"] for t in _q(idb, "SELECT qty, entry FROM trades WHERE account=? "
                                                                  "AND status='open'", (acc,)))
            day_dd = 1 - eq / a["day_start_equity"] if a["day_start_equity"] else 0
            out.append({"account": acc, "equity": round(eq, 2), "exposure_x": round(notional / eq, 2) if eq else 0,
                        "from_peak_pct": round((eq / a["peak_equity"] - 1) * 100, 2) if a["peak_equity"] else 0,
                        "day_pct": round(-day_dd * 100, 2), "day_limit_pct": -prof.get("daily_loss_stop", 0.03) * 100,
                        "kill_at": round(a["peak_equity"] * (1 - prof.get("kill_switch_drawdown", 0.15)), 2),
                        "max_lev": prof.get("max_leverage", 5)})
        return out

    def overview(self) -> dict:
        return {"now": self.now, "accounts": self.accounts(), "equity": self.equity_series(),
                "heartbeat": self.heartbeat(), "ai": self.ai_spend(), "risk": self.risk()}

    # ------------------------------------------------------------------ decisions
    def _ai_records(self, db_name: str) -> list[dict]:
        rows = _q(self.db(db_name), "SELECT * FROM ai_decisions ORDER BY ts DESC LIMIT 500")
        for r in rows:
            r["detail"] = json.loads(r["detail"] or "{}")
            r["chart"] = Path(r["chart_path"]).name if r.get("chart_path") else None
        return rows

    def decisions(self, limit: int = 60) -> list[dict]:
        idb = self.db("intraday.db")
        rows = _q(idb, "SELECT * FROM decisions WHERE account IN ('id_plain','id_ai') ORDER BY id DESC LIMIT ?",
                  (limit * 3,))
        trades = {t["id"]: t for t in _q(idb, "SELECT * FROM trades")}
        ai = [r for r in self._ai_records("ai_memory_intraday.db") if r["agent"] == "analyst"]
        cards: dict[tuple, dict] = {}
        for r in rows:
            s = json.loads(r["setup"] or "{}")
            key = (s.get("symbol"), s.get("ts"))
            c = cards.setdefault(key, {"kind": "intraday", "ts": s.get("ts") or r["ts"], "coin": (s.get("symbol") or "").split("/")[0],
                                       "setup": s.get("playbook"), "direction": s.get("direction"),
                                       "reasons": s.get("reasons", []), "price": (s.get("features") or {}).get("price"),
                                       "plain": None, "ai": None, "ai_trade": None})
            risk = json.loads(r["risk"] or "null") or {}
            plan = (json.loads(r["analyst"] or "null") or {}).get("plan") or {}
            t = trades.get(r["trade_id"]) if r["trade_id"] else None
            entry = {"outcome": r["outcome"], "limit": plan.get("limit_price") or plan.get("entry"), "stop": plan.get("stop"),
                     "tp1": plan.get("tp1"), "qty": risk.get("qty"), "lev": risk.get("leverage"),
                     "risk_usd": risk.get("risk_usd"), "reasons": risk.get("reasons"),
                     "trade": _trade_view(t, risk.get("risk_usd")) if t else None}
            if r["account"] == "id_plain":
                c["plain"] = entry
            else:
                c["ai_trade"] = entry
        for c in cards.values():
            near = [a for a in ai if a["coin"] == c["coin"] and abs((a["ts"] or 0) - (c["ts"] or 0)) <= 20 * 60_000]
            if near:
                a = near[0]
                d = a["detail"]
                c["ai"] = {"verdict": a["verdict"], "decision": d.get("decision"), "reasons": d.get("reasons"),
                           "chart_read": d.get("chart_read"), "confidence": d.get("confidence"),
                           "chart": a["chart"], "move_pct": a["move_pct"], "correct": a["correct"],
                           "scored": a["eval_ts"] is not None}
        out = sorted(cards.values(), key=lambda c: c["ts"] or 0, reverse=True)[:limit]
        # daily AI calls (benchmark account) as compact cards
        for a in self._ai_records("ai_memory.db")[:20]:
            if a["agent"] in ("analyst", "news"):
                d = a["detail"]
                out.append({"kind": "daily_ai", "ts": a["ts"], "coin": a["coin"], "setup": f"daily {a['kind']}",
                            "direction": None, "reasons": [], "price": a["price"], "plain": None, "ai_trade": None,
                            "ai": {"verdict": a["verdict"], "decision": d.get("decision") or d.get("action"),
                                   "reasons": d.get("reasons") or d.get("title") or d.get("why"),
                                   "chart_read": d.get("chart_read"), "chart": a["chart"], "move_pct": a["move_pct"],
                                   "correct": a["correct"], "scored": a["eval_ts"] is not None}})
        return sorted(out, key=lambda c: c["ts"] or 0, reverse=True)[:limit]

    # ------------------------------------------------------------------ scorecard
    def _risk_by_trade(self, idb) -> dict[int, float]:
        out = {}
        for r in _q(idb, "SELECT trade_id, risk FROM decisions WHERE trade_id IS NOT NULL"):
            out[r["trade_id"]] = (json.loads(r["risk"] or "{}") or {}).get("risk_usd")
        return out

    def scorecard(self) -> dict:
        idb = self.db("intraday.db")
        risk = self._risk_by_trade(idb)
        stats = {}
        for acc in INTRADAY:
            ts = _q(idb, "SELECT * FROM trades WHERE account=? AND status='closed'", (acc,))
            wins = [t["net_pnl"] for t in ts if (t["net_pnl"] or 0) > 0]
            losses = [-t["net_pnl"] for t in ts if (t["net_pnl"] or 0) < 0]
            rs = [t["net_pnl"] / risk[t["id"]] for t in ts if risk.get(t["id"])]
            stats[acc] = {"trades": len(ts), "win_rate": round(100 * len(wins) / len(ts), 1) if ts else None,
                          "avg_r": round(sum(rs) / len(rs), 3) if rs else None,
                          "profit_factor": round(sum(wins) / sum(losses), 2) if losses else None,
                          "fees": round(sum((t["entry_fee"] or 0) + (t["exit_fee"] or 0) for t in ts), 2),
                          "net": round(sum(t["net_pnl"] or 0 for t in ts), 2)}
        # vetoes: what did the rules-only account make on the setups the AI blocked?
        trades = {t["id"]: t for t in _q(idb, "SELECT * FROM trades")}
        dec = _q(idb, "SELECT account, setup, outcome, trade_id FROM decisions WHERE account IN ('id_plain','id_ai')")
        by_key: dict = {}
        for r in dec:
            s = json.loads(r["setup"] or "{}")
            by_key.setdefault((s.get("symbol"), s.get("ts")), {})[r["account"]] = r
        avoided = blocked = 0.0
        vetoes = vetoes_resolved = 0
        for k, v in by_key.items():
            if v.get("id_ai", {}).get("outcome") != "rejected_ai":
                continue
            vetoes += 1
            p = v.get("id_plain")
            t = trades.get(p["trade_id"]) if p and p.get("trade_id") else None
            if t and t["status"] == "closed":
                vetoes_resolved += 1
                if t["net_pnl"] < 0:
                    avoided += -t["net_pnl"]
                else:
                    blocked += t["net_pnl"]
        spend = self.ai_spend()
        mem = self.db("ai_memory_intraday.db")
        acc = _q(mem, "SELECT verdict, COUNT(*) n, SUM(correct) ok FROM ai_decisions WHERE correct IS NOT NULL "
                      "GROUP BY verdict")
        lessons = []
        for f, scope in (("ai_memory_intraday.db", "intraday"), ("ai_memory.db", "daily")):
            for l in _q(self.db(f), "SELECT id, ts, text, rule_change, status, source FROM lessons ORDER BY id DESC"):
                lessons.append({**l, "scope": scope})
        from ..ai.news import effective
        raw = []
        try:
            raw = json.loads((self.dir / "news_hub.json").read_text()).get("items", [])
        except (OSError, ValueError):
            st = _q(self.db("daily_ai.db"), "SELECT v FROM kv WHERE k='state'")
            raw = json.loads(st[0]["v"]).get("ai_news_recent", []) if st else []
        news = [{**{k: x.get(k) for k in ("title", "source", "direction", "coins", "scored_ts", "scope", "category", "why")},
                 "severity": effective(x, raw)} for x in raw]
        news = sorted([n for n in news if n["severity"] >= 2], key=lambda n: (-n["severity"], -(n["scored_ts"] or 0)))[:25]
        return {"accounts": stats, "vetoes": vetoes, "vetoes_resolved": vetoes_resolved,
                "losses_avoided": round(avoided, 2), "winners_blocked": round(blocked, 2), "ai_cost": spend["all_time"],
                "net_value": round(avoided - blocked - spend["all_time"], 2),
                "accuracy": {r["verdict"]: {"scored": r["n"], "right": int(r["ok"] or 0)} for r in acc},
                "lessons": lessons, "news": sorted(news, key=lambda x: -(x.get("scored_ts") or 0))[:20]}

    # ------------------------------------------------------------------ chart overlays
    def chart_overlays(self, coin: str) -> dict:
        idb = self.db("intraday.db")
        trades = [t for t in _q(idb, "SELECT * FROM trades WHERE account IN " + INTRADAY_SQL)
                  if t["symbol"].split("/")[0] == coin]
        markers, lines = [], []
        for t in trades:
            markers.append({"ts": t["opened_ts"], "kind": "entry", "side": t["side"], "account": t["account"],
                            "price": t["entry"]})
            if t["status"] == "closed":
                markers.append({"ts": t["closed_ts"], "kind": "exit", "side": t["side"], "account": t["account"],
                                "price": t["exit_price"], "pnl": t["net_pnl"], "reason": t["exit_reason"]})
            else:
                p = json.loads(t["position"] or "{}")
                lines.append({"account": t["account"], "kind": "entry", "price": t["entry"]})
                lines.append({"account": t["account"], "kind": "stop", "price": p.get("stop", t["stop"])})
                if p.get("tp1"):
                    lines.append({"account": t["account"], "kind": "target", "price": p["tp1"]})
        for acc in INTRADAY:
            kv = _q(idb, "SELECT v FROM kv WHERE k=?", (f"orders:{acc}",))
            for o in json.loads(kv[0]["v"]) if kv else []:
                if o["symbol"].split("/")[0] == coin:
                    lines.append({"account": acc, "kind": "order", "price": o["price"]})
        # AI vetoes as ghosts, with the rules-only account's outcome on the same setup
        ghosts = []
        for c in self.decisions(200):
            if c["kind"] == "intraday" and c["coin"] == coin and c.get("ai_trade") and \
                    c["ai_trade"]["outcome"] == "rejected_ai":
                pt = (c.get("plain") or {}).get("trade")
                ghosts.append({"ts": c["ts"], "direction": c["direction"], "price": c["price"], "setup": c["setup"],
                               "plain_pnl": pt["pnl"] if pt else None, "plain_exit_ts": pt["closed"] if pt else None,
                               "plain_exit": pt["exit"] if pt else None, "reason": (c.get("ai") or {}).get("reasons")})
        return {"markers": sorted(markers, key=lambda m: m["ts"] or 0), "lines": lines, "ghosts": ghosts}


def _trade_view(t: dict, risk_usd: float | None) -> dict:
    return {"id": t["id"], "status": t["status"], "entry": t["entry"], "exit": t["exit_price"], "pnl": t["net_pnl"],
            "r": round(t["net_pnl"] / risk_usd, 2) if (t["net_pnl"] is not None and risk_usd) else None,
            "reason": t["exit_reason"], "opened": t["opened_ts"], "closed": t["closed_ts"]}


# ====================================================================== v2 endpoints
def _period_start(period: str, now: int) -> int:
    return {"1d": now - DAY, "1w": now - 7 * DAY, "1m": now - 30 * DAY}.get(period, 0)


def _risk_line(risk: dict, dec) -> str:
    coin = (dec or {}).get("symbol", "").split("/")[0] if dec else ""
    qty, lev = risk.get("qty"), risk.get("leverage")
    try:
        q = f"{float(qty):.4g}"
    except (TypeError, ValueError):
        q = str(qty)
    return f"{q} {coin} at {lev}x".replace("  ", " ")


class DataV2(Data):
    # ------------------------------------------------------------------ agent desk
    def agents(self) -> dict:
        idb = self.db("intraday.db")
        mem = self.db("ai_memory_intraday.db")
        last_dec = (_q(idb, "SELECT * FROM decisions WHERE account IN ('id_plain','id_ai') ORDER BY id DESC LIMIT 1") or [None])[0]
        brief_row = (_q(idb, "SELECT * FROM briefs ORDER BY id DESC LIMIT 1") or [None])[0]
        brief = json.loads(brief_row["brief"]) if brief_row else None
        def ai_last(agent):
            r = (_q(mem, "SELECT * FROM ai_decisions WHERE agent=? ORDER BY ts DESC LIMIT 1", (agent,)) or [None])[0]
            if r:
                r["detail"] = json.loads(r["detail"] or "{}")
                r["chart"] = Path(r["chart_path"]).name if r.get("chart_path") else None
            return r
        hb = {j["job"]: j for j in self.heartbeat()}
        last_order = (_q(idb, "SELECT ts, account, kind, detail FROM events WHERE kind IN ('order','filled','closed') "
                              "ORDER BY ts DESC LIMIT 1") or [None])[0]
        if not last_order:
            o = (_q(idb, "SELECT ts, account, symbol, direction, playbook FROM decisions WHERE outcome='ordered' "
                         "AND account IN ('id_plain','id_ai') ORDER BY id DESC LIMIT 1") or [None])[0]
            if o:
                last_order = {"ts": o["ts"], "account": o["account"], "kind": "order",
                              "detail": f"{o['direction'].upper()} {o['symbol'].split('/')[0]} limit order placed ({'AI' if o['account'] == 'id_ai' else 'rules'})"}
        review = (_q(mem, "SELECT * FROM reviews ORDER BY id DESC LIMIT 1") or [None])[0]
        if review:
            review["review"] = json.loads(review["review"] or "{}")
            review["trade"] = json.loads(review["trade"] or "{}")
        strat = None
        sdir = self.dir / "strategist"
        if sdir.exists():
            files = sorted(sdir.glob("*.json"))
            if files:
                strat = json.loads(files[-1].read_text())
        news = []
        try:
            from ..ai.news import effective
            raw = json.loads((self.dir / "news_hub.json").read_text()).get("items", [])
            news = [{**x, "severity": effective(x, raw)} for x in raw[-8:]]
        except (OSError, ValueError):
            pass
        shadow_n = (_q(idb, "SELECT COUNT(*) n, MAX(ts) t FROM shadow") or [{"n": 0, "t": None}])[0]
        scans = _q(idb, "SELECT k, v FROM kv WHERE k LIKE 'scanned:%'")
        last_scan = max((int(json.loads(r["v"])) for r in scans), default=None)
        a = self.cfg.get("ai") or {}
        models = a.get("models") or {}
        dec_setup = json.loads(last_dec["setup"]) if last_dec else None
        risk = json.loads(last_dec["risk"] or "null") if last_dec else None
        lv_row = (_q(idb, "SELECT ts, symbol, brief FROM briefs ORDER BY id DESC LIMIT 1") or [None])[0]
        sr = (json.loads(lv_row["brief"]).get("support_resistance") if lv_row else None) or None
        nodes = [
            {"id": "levels", "name": "Level Reader", "kind": "code", "model": "free data",
             "role": "Finds support and resistance from 1h/4h turning points and the week's busiest prices, scores each 1-3, and checks whether price is in a confirmed range. Feeds the brief and the Range account.",
             "last_ts": lv_row["ts"] if lv_row else None, "state": "ready" if sr else "idle",
             "input": "1h / 4h / 15m candles",
             "summary": (f"{lv_row['symbol'].split('/')[0]}: support {sr['support'][0]['price']:,.6g}, resistance {sr['resistance'][0]['price']:,.6g}"
                         + (" · in a range" if (sr.get("range_now") or {}).get("confirmed") else "")
                         if sr and sr.get("support") and sr.get("resistance") else "Levels go into the next brief"),
             "output": sr},
            {"id": "scanner", "name": "Scanner", "kind": "code", "model": "rules",
             "role": "Every 15 min: flags liquidation flushes (BTC) and, at each 4h close, 55-bar 4h breakouts (BTC/ETH/SOL/BNB/DOGE), in the 4h + daily trend direction. For the experimental Range account: bounces off strong support/resistance.",
             "last_ts": (last_scan + 900_000) if last_scan else hb.get("intraday", {}).get("last"),
             "state": "idle", "summary": (f"Last setup: {dec_setup['playbook']} {dec_setup['direction']} {dec_setup['symbol'].split('/')[0]}"
                                          if dec_setup else "No setups yet"),
             "output": {"last_setup": dec_setup and {k: dec_setup.get(k) for k in ("symbol", "playbook", "direction", "reasons", "ts")},
                        "shadow_scored": shadow_n["n"]}},
            {"id": "brief", "name": "Market Brief", "kind": "code", "model": "free data",
             "role": "Builds the context sheet: structure, levels, volatility, funding, OI, long/short, taker flow, order book, BTC, session, macro, news, account, record, costs.",
             "last_ts": brief_row["ts"] if brief_row else None, "state": "ready" if brief else "idle",
             "summary": (f"{brief['coin']} · {brief.get('session')} · vol {brief.get('volatility', {}).get('label')}" if brief else "Waiting for a setup"),
             "output": brief},
            {"id": "analyst", "name": "Chart Analyst", "kind": "ai", "model": models.get("analyst"),
             "role": "Reads 4h/1h/15m charts plus the brief. Approves, vetoes, tightens the stop or cuts size. Never adds risk."},
            {"id": "challenger", "name": "Risk Challenger", "kind": "ai", "model": models.get("challenger"),
             "role": "Argues against every approved trade. A serious objection blocks it."},
            {"id": "risk", "name": "Risk Layer", "kind": "code", "model": "rules",
             "role": "Final word: 1% risk sizing, max 5x, up to 4 positions (1 per coin), daily -3% stop, weekly -8% pause, -15% kill switch, macro blackouts.",
             "last_ts": last_dec["ts"] if last_dec else None,
             "state": ("blocked" if last_dec and last_dec["outcome"] == "rejected_risk" else "approved" if risk and risk.get("approved") else "idle"),
             "summary": ("Last: " + (", ".join(risk.get("reasons") or []) or f"approved, {_risk_line(risk, last_dec)}")) if risk else "No decisions yet",
             "output": risk},
            {"id": "executor", "name": "Executor", "kind": "code", "model": "paper sim",
             "role": "Places maker limit orders in the paper simulator: Hyperliquid fees, funding, partial take-profit, trailing stop.",
             "last_ts": last_order["ts"] if last_order else None, "state": "done" if last_order else "idle",
             "summary": (last_order["detail"][:110] if last_order else "No orders yet"), "output": last_order},
            {"id": "manager", "name": "Trade Manager", "kind": "ai", "model": models.get("manager"),
             "role": "Hourly check of open AI-account positions: hold, tighten or exit early. Escalates to Sonnet on big changes."},
            {"id": "reviewer", "name": "Reviewer", "kind": "ai", "model": models.get("reviewer"),
             "role": "Explains each closed trade and proposes a lesson for the owner to approve.",
             "last_ts": review["ts"] if review else None, "state": "done" if review else "idle",
             "summary": (review["review"].get("lesson") or review["review"].get("cause")) if review else "No closed trades yet",
             "output": review},
            {"id": "strategist", "name": "Strategist", "kind": "ai", "model": models.get("strategist"),
             "role": "Weekly: finds patterns, proposes skip-rules, each backtested on 2020-2026 before the owner sees it.",
             "last_ts": None, "state": "done" if strat else "idle",
             "summary": (strat or {}).get("summary") or "First run: Monday 06:05 UTC", "output": strat},
            {"id": "news", "name": "News Scout", "kind": "ai", "model": models.get("news"),
             "role": "Headlines from news sites, regulators, US security agencies and exchange status pages, scored 0-10. 4+ blocks trades against the news, 6+ closes them and halves size (all accounts). Free macro calendar drives blackouts.",
             "last_ts": max((n.get("scored_ts") or 0 for n in news), default=None), "state": "ready" if news else "idle",
             "summary": (news[-1]["title"] if news else "No significant headlines in 24h"), "output": {"items": news}},
        ]
        for n in nodes:
            if n["id"] in ("analyst", "challenger", "manager"):
                r = ai_last(n["id"])
                d = (r or {}).get("detail") or {}
                v = (r or {}).get("verdict")
                n["last_ts"] = r["ts"] if r else None
                n["state"] = {"veto": "vetoed", "approve": "approved", "exit": "exited", "tighten_stop": "tightened",
                              "hold": "holding"}.get(v, "idle")
                n["summary"] = (d.get("reasons") or "; ".join(d.get("objections") or []) or "—") if r else "Not called yet"
                n["output"] = r
        flow = []
        for r in _q(idb, "SELECT account, ts, outcome, setup FROM decisions WHERE account IN " + INTRADAY_SQL + " "
                         "ORDER BY id DESC LIMIT 12"):
            s = json.loads(r["setup"] or "{}")
            flow.append({"account": r["account"], "ts": s.get("ts") or r["ts"], "outcome": r["outcome"],
                         "coin": (s.get("symbol") or "").split("/")[0], "setup": s.get("playbook"), "direction": s.get("direction")})
        inputs = {"scanner": "Closed 15m / 4h candles, all 5 coins", "brief": "Setup + market data + levels + news",
                  "analyst": "Brief + 4h/1h/15m chart images", "challenger": "Analyst's approval + brief",
                  "risk": "Plan + account state", "executor": "Sized order", "manager": "Open AI positions, hourly",
                  "reviewer": "Each closed trade + the AI calls on it", "strategist": "Week of trades, vetoes, shadow scores",
                  "news": "Headlines from news, regulators, exchanges"}
        for n in nodes:
            n.setdefault("input", inputs.get(n["id"]))
        return {"nodes": nodes, "recent": flow, "runs": self.runs(idb, mem), "ai_mode": a.get("mode", "stub")}

    def learning(self) -> dict:
        """Decision reviews, what was learned, what changed, and what self-healed (AI & news page, Health panel)."""
        from ..decision_review import STAGES
        def js(name):
            try:
                return json.loads((self.dir / name).read_text())
            except (OSError, ValueError):
                return {}
        changes = []
        try:
            changes = [json.loads(l) for l in (self.dir / "changelog.jsonl").read_text().splitlines()[-40:] if l.strip()][::-1]
        except (OSError, ValueError):
            pass
        idb = self.db("intraday.db")
        rows = _q(idb, "SELECT * FROM decision_reviews WHERE stage != 'unreviewed' ORDER BY ts DESC LIMIT 400")
        by: dict[str, dict] = {}
        for r in rows:
            g = by.setdefault(r["stage"], {"stage": r["stage"], "name": STAGES.get(r["stage"], (r["stage"],))[0],
                                           "call": STAGES.get(r["stage"], ("", ""))[1], "right": 0, "wrong": 0, "no_difference": 0, "r": 0.0})
            g[r["verdict"]] = g.get(r["verdict"], 0) + 1
            g["r"] = round(g["r"] + (r["r_effect"] or 0), 2)
        recent = []
        for r in rows[:60]:
            ai = json.loads(r["ai_review"]) if r.get("ai_review") else None
            recent.append({"ts": r["ts"], "coin": r["symbol"].split("/")[0], "setup": r["playbook"], "direction": r["direction"],
                           "stage": r["stage"], "name": STAGES.get(r["stage"], (r["stage"],))[0], "call": r["call"],
                           "verdict": r["verdict"], "r_net": r["r_net"], "r_effect": r["r_effect"], "move_4h": r["move_4h_pct"],
                           "move_24h": r["move_24h_pct"], "clear": bool(r["clear_mistake"]), "ai": ai, "lesson_id": r["lesson_id"]})
        pending = (_q(idb, "SELECT COUNT(*) n FROM shadow s WHERE NOT EXISTS (SELECT 1 FROM decision_reviews d WHERE d.shadow_id = s.id)")
                   or [{"n": 0}])[0]["n"]
        return {"stages": sorted(by.values(), key=lambda g: (g["call"], g["stage"])), "recent": recent, "pending": pending,
                "rollup": js("learning.json"), "health": js("health.json"), "changes": changes}

    def setups(self, limit: int = 120) -> list[dict]:
        return self.runs(self.db("intraday.db"), self.db("ai_memory_intraday.db"), limit)

    def runs(self, idb, mem, limit: int = 14) -> list[dict]:
        """Recent setups as they flowed through the desk: each stage's verdict, per account."""
        rows = _q(idb, "SELECT account, ts, outcome, setup, analyst, risk, trade_id FROM decisions WHERE account IN " + INTRADAY_SQL +
                  " ORDER BY id DESC LIMIT ?", (limit * 8,))
        ai = _q(mem, "SELECT ts, account, coin, agent, verdict, detail FROM ai_decisions WHERE agent IN ('analyst','challenger') "
                     "ORDER BY ts DESC LIMIT ?", (limit * 6,))
        runs: dict[tuple, dict] = {}
        for r in rows:
            s = json.loads(r["setup"] or "{}")
            key = (s.get("symbol"), s.get("ts"), s.get("playbook"))
            run = runs.get(key)
            if run is None:
                if len(runs) >= limit:
                    continue
                run = runs[key] = {"ts": s.get("ts") or r["ts"], "coin": (s.get("symbol") or "").split("/")[0],
                                   "setup": s.get("playbook"), "direction": s.get("direction"),
                                   "reasons": s.get("reasons", []), "accounts": {}, "analyst": None, "challenger": None}
            risk = json.loads(r["risk"] or "null") or {}
            run["accounts"][r["account"]] = {"outcome": r["outcome"], "risk_reasons": risk.get("reasons"), "trade_id": r.get("trade_id"),
                                             "qty": risk.get("qty"), "risk_usd": risk.get("risk_usd")}
        for run in runs.values():
            for a in ai:
                if a["coin"] == run["coin"] and abs((a["ts"] or 0) - (run["ts"] or 0)) <= 20 * 60_000 and not run[a["agent"]]:
                    d = json.loads(a["detail"] or "{}")
                    run[a["agent"]] = {"verdict": a["verdict"], "account": a["account"],
                                       "text": d.get("reasons") or "; ".join(d.get("objections") or []) or None,
                                       "severity": d.get("severity"), "confidence": d.get("confidence")}
        for r in _q(idb, "SELECT ts, symbol, playbook, stage, verdict, r_effect FROM decision_reviews WHERE ts >= ?",
                    (min([k[1] or 0 for k in runs] or [0]),)):
            run = runs.get((r["symbol"], r["ts"], r["playbook"]))
            if run is not None:
                run.setdefault("reviews", []).append({"stage": r["stage"], "verdict": r["verdict"], "r": r["r_effect"]})
        return sorted(runs.values(), key=lambda r: -(r["ts"] or 0))

    # ------------------------------------------------------------------ markets (brief per coin)
    def markets(self, builder, snaps: dict) -> dict:
        out = {}
        from ..scanner import compute_features
        for sym, snap in snaps.items():
            coin = sym.split("/")[0]
            try:
                f, _ = compute_features(snap)
                sd = {"symbol": sym, "playbook": "market_view", "direction": None, "ts": snap.ts, "features": f, "reasons": []}
                b = builder.build(sd, None, snap, snaps)
                c1d = snap.candles["1h"]
                b["change_24h_pct"] = round((snap.last / float(c1d["close"].iloc[-25]) - 1) * 100, 2) if len(c1d) > 25 else None
                if len(c1d) > 25:
                    b["high_24h"], b["low_24h"] = float(c1d["high"].iloc[-24:].max()), float(c1d["low"].iloc[-24:].min())
                b["last"] = snap.last
                out[coin] = b
            except Exception as e:  # noqa: BLE001
                out[coin] = {"coin": coin, "error": type(e).__name__}
        return out

    # ------------------------------------------------------------------ analytics
    def analytics(self, period: str = "all") -> dict:
        idb = self.db("intraday.db")
        p0 = _period_start(period, self.now)
        risk = self._risk_by_trade(idb)
        series = self.equity_series()
        out = {"period": period, "accounts": {}, "daily": {}, "r_values": {}, "equity": {}, "drawdown": {}}
        for acc in INTRADAY:
            ts = _q(idb, "SELECT * FROM trades WHERE account=? AND status='closed' AND closed_ts>=? ORDER BY closed_ts", (acc, p0))
            rs = [round(t["net_pnl"] / risk[t["id"]], 3) for t in ts if risk.get(t["id"])]
            wins = [t["net_pnl"] for t in ts if t["net_pnl"] > 0]
            losses = [-t["net_pnl"] for t in ts if t["net_pnl"] < 0]
            daily: dict[str, float] = {}
            for t in ts:
                k = datetime.fromtimestamp(t["closed_ts"] / 1000, timezone.utc).strftime("%Y-%m-%d")
                daily[k] = round(daily.get(k, 0) + t["net_pnl"], 4)
            out["daily"][acc] = daily
            out["r_values"][acc] = rs
            out["accounts"][acc] = {"trades": len(ts), "net": round(sum(t["net_pnl"] for t in ts), 2),
                                    "win_rate": round(100 * len(wins) / len(ts), 1) if ts else None,
                                    "avg_r": round(sum(rs) / len(rs), 3) if rs else None,
                                    "profit_factor": round(sum(wins) / sum(losses), 2) if losses else None,
                                    "fees": round(sum((t["entry_fee"] or 0) + (t["exit_fee"] or 0) for t in ts), 2),
                                    "funding": round(sum(t["funding"] or 0 for t in ts), 2),
                                    "best": round(max([t["net_pnl"] for t in ts], default=0), 2),
                                    "worst": round(min([t["net_pnl"] for t in ts], default=0), 2)}
        for k in (*INTRADAY, "hold_btc", "main_sma200"):
            s = [p for p in series.get(k, []) if p[0] >= p0]
            if not s:
                continue
            base = s[0][1]
            out["equity"][k] = [[t, round(v / base * 100 - 100, 3)] for t, v in s]   # % return within the period
            peak, dd = -1e18, []
            for t, v in s:
                peak = max(peak, v)
                dd.append([t, round((v / peak - 1) * 100, 3)])
            out["drawdown"][k] = dd
        return out

    # ------------------------------------------------------------------ shadow + filters
    def shadow(self) -> dict:
        idb = self.db("intraday.db")
        rows = _q(idb, "SELECT playbook, status, COALESCE(ai_verdict,'-') ai, COUNT(*) n, SUM(filled) filled, "
                       "SUM(CASE WHEN r_net>0 THEN 1 ELSE 0 END) wins, AVG(CASE WHEN filled=1 THEN r_net END) avg_r "
                       "FROM shadow WHERE eval_ts IS NOT NULL GROUP BY playbook, status, ai")
        recent = _q(idb, "SELECT ts, symbol, playbook, direction, status, ai_verdict, challenger, filter, r_net, "
                         "exit_reason, filled FROM shadow ORDER BY ts DESC LIMIT 40")
        pending = (_q(idb, "SELECT COUNT(*) n FROM shadow WHERE eval_ts IS NULL") or [{"n": 0}])[0]["n"]
        return {"groups": rows, "recent": recent, "pending": pending}

    def filters(self) -> dict:
        try:
            d = json.loads((self.dir / "filters.json").read_text())
        except (OSError, ValueError):
            d = {"active": [], "proposed": []}
        d["regime_rules"] = (self.cfg.get("intraday") or {}).get("regime_rules") or []
        effect = []
        mem = self.db("ai_memory_intraday.db")
        for l in _q(mem, "SELECT id, text, approved_ts, status FROM lessons WHERE status IN ('approved','trial')"):
            effect.append(l)
        d["lessons_approved"] = effect
        return d

    # ------------------------------------------------------------------ trade replay
    def trades(self, limit: int = 100) -> list[dict]:
        idb = self.db("intraday.db")
        risk = self._risk_by_trade(idb)
        rows = _q(idb, "SELECT * FROM trades WHERE account IN " + INTRADAY_SQL + " ORDER BY opened_ts DESC LIMIT ?", (limit,))
        return [{"id": t["id"], "account": t["account"], "coin": t["symbol"].split("/")[0], "side": t["side"],
                 "setup": t["playbook"], "entry": t["entry"], "exit": t["exit_price"], "pnl": t["net_pnl"],
                 "r": round(t["net_pnl"] / risk[t["id"]], 2) if (t["net_pnl"] is not None and risk.get(t["id"])) else None,
                 "risk_usd": risk.get(t["id"]), "lev": t["leverage"],
                 "fees": round((t["entry_fee"] or 0) + (t["exit_fee"] or 0), 4), "funding": t["funding"],
                 "reason": t["exit_reason"], "opened": t["opened_ts"], "closed": t["closed_ts"], "status": t["status"],
                 "experimental": bool(ACCOUNTS.get(t["account"], {}).get("experimental"))}
                for t in rows]

    def trade(self, trade_id: int) -> dict | None:
        idb = self.db("intraday.db")
        t = (_q(idb, "SELECT * FROM trades WHERE id=?", (trade_id,)) or [None])[0]
        if not t:
            return None
        dec = (_q(idb, "SELECT * FROM decisions WHERE trade_id=?", (trade_id,)) or [None])[0]
        setup = json.loads(dec["setup"]) if dec else {}
        brief = None
        b = _q(idb, "SELECT brief FROM briefs WHERE ts=? AND symbol=? ORDER BY id DESC LIMIT 1", (setup.get("ts"), t["symbol"]))
        if b:
            brief = json.loads(b[0]["brief"])
        coin = t["symbol"].split("/")[0]
        mem = self.db("ai_memory_intraday.db")
        end = t["closed_ts"] or self.now
        calls = []
        # rules-only trades never consult the AI; AI accounts share the analyst's call (id_aggr copies id_ai)
        acfg = (self.cfg.get("accounts") or {}).get(t["account"]) or {}
        uses_ai = bool(acfg.get("ai") or acfg.get("ai_from")) or t["account"] in ("id_ai", "id_aggr", "id_range")
        ai_acct = acfg.get("ai_from") or t["account"]
        rows = _q(mem, "SELECT ts, account, agent, kind, verdict, detail, chart_path FROM ai_decisions WHERE coin=? AND ts BETWEEN ? AND ? "
                       "ORDER BY ts", (coin, (t["opened_ts"] or 0) - 2 * HOUR, end + HOUR)) if uses_ai else []
        for r in rows:
            if r.get("account") and r["account"] not in (ai_acct, t["account"]):
                continue
            d = json.loads(r["detail"] or "{}")
            calls.append({"ts": r["ts"], "agent": r["agent"], "verdict": r["verdict"],
                          "text": d.get("reasons") or "; ".join(d.get("objections") or []),
                          "chart_read": d.get("chart_read"), "severity": d.get("severity"),
                          "chart": Path(r["chart_path"]).name if r.get("chart_path") else None})
        pos = json.loads(t["position"] or "{}")
        risk = json.loads(dec["risk"] or "null") if dec else None
        risk_usd = self._risk_by_trade(idb).get(trade_id)
        review = json.loads(t["review"]) if t.get("review") else None
        if not review:
            rv = _q(mem, "SELECT review FROM reviews WHERE trade LIKE ? ORDER BY id DESC LIMIT 1", (f'%"id": {trade_id},%',))
            review = json.loads(rv[0]["review"]) if rv else None
        return {"trade": {k: t[k] for k in ("id", "account", "symbol", "side", "playbook", "qty", "leverage", "entry", "stop",
                                             "target", "exit_price", "net_pnl", "exit_reason", "opened_ts", "closed_ts", "status")},
                "tp1": pos.get("tp1") or (json.loads(dec["analyst"] or "{}").get("plan") or {}).get("tp1") if dec else None,
                "setup": setup, "brief": brief, "calls": calls, "coin": coin, "window": [(t["opened_ts"] or 0) - 6 * HOUR, end + 3 * HOUR],
                "risk": risk, "risk_usd": risk_usd, "r": round(t["net_pnl"] / risk_usd, 2) if (t["net_pnl"] is not None and risk_usd) else None,
                "fees": round((t["entry_fee"] or 0) + (t["exit_fee"] or 0), 4), "funding": t["funding"],
                "half_taken": bool(pos) and pos.get("tp1") is None and bool(pos.get("partial_pnl")),
                "partial_pnl": pos.get("partial_pnl"), "stop_now": pos.get("stop"), "review": review,
                "experimental": bool(ACCOUNTS.get(t["account"], {}).get("experimental"))}
