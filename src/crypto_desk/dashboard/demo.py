"""DEMO data for the dashboard: a seeded, fake three-week history in a temporary folder.

Never touches the real data/ folder. The dashboard shows a DEMO banner whenever it runs on this data.
"""
from __future__ import annotations

import json
import random
import sqlite3
from pathlib import Path

import numpy as np

from ..ai.memory import Memory
from ..daily_desk import State, Store
from ..journal import Journal
from ..simulator import Account, Fill, Position

DAY, BAR = 86_400_000, 900_000
VETO_READS = [
    ("Long into the 4h MA50 from below with 1h RSI at 71; the 47.8k shelf is overhead and volume on the flush bar "
     "was below average.", "Buying straight into resistance after a stretched bounce, with no volume confirmation."),
    ("Short setup against a 4h trend that just printed a higher low; 15m swept the low but closed weak.",
     "The higher timeframe disagrees and the sweep shows absorption, not distribution."),
    ("Stop sits 0.1% away inside the 15m range; first target is under the session VWAP.",
     "Stop inside noise and the first target doesn't cover costs."),
]
APPROVE_READS = [
    ("Clean sweep of the Asia low into the 1h demand zone, strong close back above, volume 2.4x average.",
     "Stop-hunt into support with a strong reclaim; structure supports the stop."),
    ("Flush into the prior day's low on 3x volume, wick rejection, 4h uptrend intact.",
     "Classic liquidation flush in trend direction; target has room to the 15m VWAP."),
]


def _walk(start: float, n: int, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    r = rng.normal(0.00002, 0.0035, n)
    r[n // 3: n // 2] += 0.0006           # a trending leg
    r[2 * n // 3: 3 * n // 4] -= 0.0007   # a sell-off
    return start * np.cumprod(1 + r)


def seed(out: Path, now_ms: int, days: int = 21, seed_: int = 7) -> Path:
    out.mkdir(parents=True, exist_ok=True)
    (out / "charts").mkdir(exist_ok=True)
    random.seed(seed_)
    n = days * 96
    t0 = (now_ms // BAR) * BAR - n * BAR
    candles = {}
    state = None
    for coin, start, s in (("BTC", 45200.0, 1), ("ETH", 1420.0, 2), ("SOL", 138.0, 3), ("BNB", 450.0, 4), ("DOGE", 0.048, 5)):
        if coin == "BNB":       # added later: generate from a saved state so the rest of the demo stays identical
            state = random.getstate()
        c = _walk(start, n + 1, s)
        dp = 2 if start > 10 else 6
        rows = []
        for i in range(n):
            o, cl = c[i], c[i + 1]
            rows.append([t0 + i * BAR, round(o, dp), round(max(o, cl) * (1 + abs(random.gauss(0, 0.0012))), dp),
                         round(min(o, cl) * (1 - abs(random.gauss(0, 0.0012))), dp), round(cl, dp),
                         round(abs(random.gauss(400, 150)), 2)])
        candles[coin] = rows
    random.setstate(state)
    (out / "demo_candles.json").write_text(json.dumps(candles))

    j = Journal(out / "intraday.db")
    j.db.execute("CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT)")
    mem = Memory(out / "ai_memory_intraday.db")
    eq = {"id_plain": 200.0, "id_ai": 200.0}
    peak = dict(eq)
    events = []
    for k in range(34):
        coin = random.choice(["BTC", "ETH"])
        rows = candles[coin]
        i = random.randint(40, n - 120)
        ts, price = rows[i][0] + BAR, rows[i][4]
        side = random.choice(["long", "short"])
        setup = random.choice(["id_flush", "id_failed_break"])
        sign = 1 if side == "long" else -1
        stop = price * (1 - sign * random.uniform(0.004, 0.009))
        tp1 = price + sign * 1.5 * abs(price - stop)
        risk_usd = 2.0
        r_mult = random.choices([-1.0, -0.05, 0.75, 1.6, 2.4], [0.5, 0.15, 0.17, 0.12, 0.06])[0]
        hold = random.randint(4, 60) * BAR
        exit_px = price + sign * r_mult * abs(price - stop)
        veto = random.random() < 0.3          # independent of the outcome: the demo must not flatter the AI
        sd = {"symbol": f"{coin}/USDC:USDC", "playbook": setup, "direction": side, "score": 0.7, "ts": ts,
              "reasons": ["15m flush 3.4 ATR on 4.1x volume" if setup == "id_flush" else
                          "1h swept the 20-bar low and closed back above it", "with the 4h + daily trend"],
              "features": {"price": price}}
        read, why = random.choice(VETO_READS if veto else APPROVE_READS)
        mem.record("id_ai", coin, "analyst", f"entry_{side}", "veto" if veto else "approve", price,
                   {"decision": "veto" if veto else "approve", "reasons": why, "confidence": 0.7,
                    "chart_read": {"trend": read, "support_resistance": "", "momentum": "", "volume": "",
                                   "divergence": ""}}, None, ts=ts)
        for acc in ("id_plain", "id_ai"):
            plan = {"limit_price": price, "entry": price, "stop": stop, "tp1": tp1}
            risk = {"approved": True, "qty": round(risk_usd / abs(price - stop), 5), "leverage": 5, "risk_usd": risk_usd}
            if acc == "id_ai" and veto:
                j.log_decision(acc, sd, "rejected_ai", analyst={"decision": "veto", "reasons": why})
                continue
            did = j.log_decision(acc, sd, "ordered", analyst={"plan": plan}, risk=risk)
            j.db.execute("UPDATE decisions SET ts=? WHERE id=?", (ts, did))
            pos = Position(account=acc, symbol=sd["symbol"], side=side, qty=risk["qty"], entry=price, leverage=5,
                           margin=risk["qty"] * price / 5, stop=stop, target=None, liq=price * (1 - sign * 0.19),
                           opened_ts=ts, entry_fee=risk["qty"] * price * 0.00015, playbook=setup, tp1=tp1, tp1_frac=0.5)
            j.open_trade(pos, setup, did)
            if ts + hold < now_ms - 2 * BAR or k < 32:
                pnl = r_mult * risk_usd
                pos.partial_pnl = 0.0
                f = Fill(pos, round(exit_px, 2), "stop" if r_mult <= 0.8 else "trail", min(ts + hold, now_ms - BAR),
                         risk["qty"] * exit_px * 0.00045, pnl + pos.entry_fee + risk["qty"] * exit_px * 0.00045)
                j.close_trade(f)
                events.append((f.ts, acc, f.net_pnl))
    for acc in ("id_plain", "id_ai"):
        e, pk = 200.0, 200.0
        pts = []
        evs = sorted([x for x in events if x[1] == acc])
        idx = 0
        for t in range(t0, now_ms, 2 * BAR):
            while idx < len(evs) and evs[idx][0] <= t:
                e += evs[idx][2]
                idx += 1
            pk = max(pk, e)
            pts.append((t, acc, round(e, 4), round(e, 4), 0))
        j.db.executemany("INSERT INTO equity VALUES (?,?,?,?,?)", pts)
        j.db.execute("INSERT OR REPLACE INTO accounts VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                     (acc, "intraday_standard", e, pk, "", e + random.uniform(-1, 1), "", e, 0, "", now_ms))
        j.db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (f"orders:{acc}", "[]"))
    j.db.commit()
    # score AI decisions older than 24h
    con = sqlite3.connect(out / "ai_memory_intraday.db")
    for rid, ts, verdict, kind in con.execute("SELECT id, ts, verdict, kind FROM ai_decisions").fetchall():
        if ts < now_ms - DAY:
            mv = random.gauss(0.0, 1.6)           # neutral: the demo shows the layout, not a result
            right = (mv < 0.5) if verdict == "veto" else (mv > 0)
            con.execute("UPDATE ai_decisions SET eval_ts=?, move_pct=?, correct=? WHERE id=?",
                        (ts + DAY, round(mv, 2), int(right), rid))
    con.commit()
    mem.add_review("id_ai", "BTC", {"pnl": -2}, {"cause": "entry_too_extended",
                   "lesson": "Skip failed-breakout longs when the 1h RSI is above 65 at the sweep.", "rule_change": None})
    mem.add_review("id_ai", "ETH", {"pnl": -2}, {"cause": "trend_failed",
                   "lesson": "Flush reversals during the US open need 2x the usual volume to hold.", "rule_change": None})
    mem.set_lesson(1, "approved")

    for acc, f in (("main_sma200", "daily.db"), ("fast_sma50", "daily_sma50.db"), ("ai_sma200", "daily_ai.db")):
        st = Store(out / f)
        state = State(cash=200, peak=200, start_ts=t0, start_btc=candles["BTC"][0][4], last_check_ts=now_ms)
        if acc == "ai_sma200":
            state.ai_news_recent = [
                {"title": "Bitcoin ETF assets plunge 21% in a week amid quantum, AI scare", "source": "The Block",
                 "severity": 2, "direction": "negative", "coins": ["BTC"], "scored_ts": now_ms - 5 * 3_600_000},
                {"title": "NSA mulls restrictions on AI-powered cryptography research", "source": "Cointelegraph",
                 "severity": 2, "direction": "negative", "coins": ["BTC", "ETH"], "scored_ts": now_ms - 9 * 3_600_000}]
        st.save(state)
        rows = [(t, 200.0, round(200 * candles["BTC"][(t - t0) // BAR][4] / candles["BTC"][0][4], 4))
                for t in range(t0, now_ms - BAR, 3_600_000)]
        st.db.executemany("INSERT INTO equity VALUES (?,?,?)", rows)
        st.db.commit()
    u = sqlite3.connect(out / "ai_usage.db")
    u.execute("CREATE TABLE IF NOT EXISTS ai_usage (ts INTEGER, month TEXT, agent TEXT, model TEXT, mode TEXT, "
              "input_tokens INTEGER, output_tokens INTEGER, cache_read INTEGER, cache_write INTEGER, cost_usd REAL, "
              "ok INTEGER, note TEXT)")
    from datetime import datetime, timezone
    month = datetime.fromtimestamp(now_ms / 1000, timezone.utc).strftime("%Y-%m")
    for i in range(120):
        agent, cost = random.choice([("news", 0.001), ("analyst", 0.014), ("reviewer", 0.009)])
        u.execute("INSERT INTO ai_usage VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                  (now_ms - i * 3_600_000, month, agent, "m", "live", 0, 0, 0, 0, cost, 1, ""))
    u.commit()
    (out / "logs").mkdir(exist_ok=True)
    _seed_v2(out, now_ms, candles, t0)
    (out / "DEMO").write_text("seeded demo data")
    return out


def _fake_brief(coin: str, price: float, side: str | None, setup: str, ts: int) -> dict:
    g = random.gauss
    sess = ["asia", "london", "overlap", "newyork", "late"][int(ts / 3_600_000) % 24 // 5]
    vr = round(abs(g(1.1, 0.35)), 2)
    atr = price * 0.006
    return {
        "coin": coin, "setup": setup, "direction": side, "price": price, "session": sess,
        "time_utc": "", "why_flagged": ["demo"],
        "structure": {tf: {"trend": random.choice(["up", "down"]), "rsi": round(g(52, 12), 1),
                           "close_vs_ema20_atr": round(g(0, 1), 2), "atr_pct": round(abs(g(0.6, 0.2)), 3)}
                      for tf in ("15m", "1h", "4h", "1d")},
        "levels": {"prev_day_high": round(price * 1.021, 2), "prev_day_low": round(price * 0.978, 2),
                   "week_open": round(price * 0.99, 2), "vwap": round(price * 1.002, 2),
                   "asia_high": round(price * 1.008, 2), "asia_low": round(price * 0.993, 2)},
        "distance_atr_1h": {"prev_day_high": round(price * 0.021 / atr, 2), "prev_day_low": round(-price * 0.022 / atr, 2),
                            "week_open": round(-price * 0.01 / atr, 2), "vwap": round(price * 0.002 / atr, 2),
                            "asia_high": round(price * 0.008 / atr, 2), "asia_low": round(-price * 0.007 / atr, 2)},
        "volatility": {"atr_pct_1h": round(abs(g(0.8, 0.3)), 3), "regime_vs_normal": vr,
                       "atr_percentile_100": round(random.random(), 2),
                       "label": "quiet" if vr < .7 else "normal" if vr < 1.5 else "elevated"},
        "positioning": {"funding_hl_8h": round(g(0.00008, 0.0001), 6), "funding_hl_24h_avg_8h": round(g(0.00007, 0.00008), 6),
                        "funding_trend": random.choice(["rising", "falling"]),
                        "funding_binanceusdm_8h": round(g(0.00006, 0.0001), 6), "funding_bybit_8h": round(g(0.00006, 0.0001), 6),
                        "funding_okx_8h": round(g(0.00005, 0.0001), 6),
                        "oi_change_1h_pct": round(g(0, 0.8), 2), "oi_change_4h_pct": round(g(0, 1.6), 2),
                        "oi_change_24h_pct": round(g(0, 3.5), 2), "long_short_account_ratio": round(abs(g(1.6, 0.4)), 3),
                        "long_accounts_pct": round(min(80, max(35, g(60, 8))), 1),
                        "taker_buy_sell_1h": round(abs(g(1, 0.15)), 3), "taker_buy_sell_4h": round(abs(g(1, 0.08)), 3),
                        "cvd_24h_base": round(g(0, 8000), 1), "book_imbalance": round(max(-.9, min(.9, g(0, .3))), 3),
                        "book_depth_usd": round(abs(g(2e7, 6e6)), 0)},
        "liquidation_proxy": {"flush_bars_last_2h": random.choice([0, 0, 0, 1, 2]), "likely_liquidations": random.random() < .2},
        "cross_asset": {"btc_change_1h_pct": round(g(0, .6), 2), "btc_change_4h_pct": round(g(0, 1.4), 2),
                        "btc_change_24h_pct": round(g(0, 3.5), 2), "corr_to_btc_48h": round(min(.98, abs(g(.85, .08))), 2)},
        "plan": {"entry": price, "stop": round(price * (0.994 if side == "long" else 1.006), 2),
                 "first_target": round(price * (1.009 if side == "long" else 0.991), 2), "stop_distance_pct": .6,
                 "stop_distance_atr_1h": 1.0, "cost_as_share_of_risk": round(abs(g(.17, .06)), 3)} if side else None,
        "macro_events_next_6h": [] if random.random() < .8 else [{"name": "USD Core CPI m/m", "ts": ts + 3 * 3_600_000, "impact": "High"}],
        "news_24h": [], "account": {"equity": 200, "today_pct": 0.2, "losing_streak": random.choice([0, 0, 1, 2, 3])},
        "setup_record": {"backtest_2020_2026": {"trades": 648, "win_rate": 39.5, "avg_r_net": .04, "profit_factor": .9}},
        "unavailable": []}


def _seed_v2(out: Path, now_ms: int, candles: dict, t0: int):
    """Briefs, shadow scores, challenger + manager calls, strategist report, news hub, filters, market view."""
    from ..context import store_brief
    from ..shadow import Shadow
    j = sqlite3.connect(out / "intraday.db")
    Shadow(j)
    mem = Memory(out / "ai_memory_intraday.db")
    decs = j.execute("SELECT id, account, setup, outcome FROM decisions").fetchall()
    seen = {}
    for did, acc, setup, outcome in decs:
        sd = json.loads(setup)
        key = (sd["symbol"], sd["ts"])
        coin = sd["symbol"].split("/")[0]
        if key not in seen:
            b = _fake_brief(coin, sd["features"]["price"], sd["direction"], sd["playbook"], sd["ts"])
            bid = store_brief(j, b, sd)
            r = random.choices([-1.0, -0.05, 0.75, 1.6, 2.2], [.5, .15, .17, .12, .06])[0]
            j.execute("INSERT OR IGNORE INTO shadow (ts, symbol, playbook, direction, price, limit_price, stop, tp1, trail_atr, "
                      "trail_mult, max_hold_h, status, reasons, brief_id, eval_ts, filled, r_net, exit_reason) "
                      "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                      (sd["ts"], sd["symbol"], sd["playbook"], sd["direction"], b["price"], b["price"], b["plan"]["stop"],
                       b["plan"]["first_target"], 1, 2, 24, "ordered", "[]", bid, sd["ts"] + DAY, 1, r,
                       "stop" if r < .8 else "trail"))
            seen[key] = True
        if acc == "id_ai":
            sev = "serious" if outcome == "rejected_ai" and random.random() < .3 else random.choice(["none", "none", "minor"])
            mem.record("id_ai", coin, "challenger", f"entry_{sd['direction']}", "veto" if sev == "serious" else "approve",
                       sd["features"]["price"], {"severity": sev, "objections": ["Funding is crowded on the long side",
                                                                                 "Prior-day high sits 0.4 ATR above the first target"]
                                                 if sev != "none" else []}, ts=sd["ts"] + 30_000)
            j.execute("UPDATE shadow SET ai_verdict=?, challenger=? WHERE ts=? AND symbol=?",
                      ("veto" if outcome == "rejected_ai" else "approve", sev, sd["ts"], sd["symbol"]))
    # extra shadow rows: stand-aside and filtered setups the accounts never saw
    for k in range(40):
        coin = random.choice(["BTC", "ETH", "SOL"])
        rows = candles[coin]
        i = random.randint(40, len(rows) - 120)
        r = random.choices([-1.0, -0.05, 0.75, 1.6], [.55, .15, .18, .12])[0]
        st = random.choice(["stand_aside", "filtered", "rejected_risk"])
        j.execute("INSERT OR IGNORE INTO shadow (ts, symbol, playbook, direction, price, limit_price, stop, tp1, trail_atr, "
                  "trail_mult, max_hold_h, status, filter, reasons, eval_ts, filled, r_net, exit_reason) "
                  "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                  (rows[i][0] + BAR, f"{coin}/USDC:USDC", random.choice(["id_flush", "id_failed_break"]),
                   random.choice(["long", "short"]), rows[i][4], rows[i][4], rows[i][4] * .994, rows[i][4] * 1.009, 1, 2, 24,
                   st, "skip low-volume signal bars" if st == "filtered" else None, "[]", rows[i][0] + DAY, 1, r,
                   "stop" if r < .8 else "trail"))
    # decision reviews: label every scored setup (moves left blank), plus two written reviews of clear AI mistakes
    from ..decision_review import DecisionReviewer
    dr = DecisionReviewer(j, {"max_ai_reviews_per_day": 100})
    dr.label_new({}, now_ms)
    due = dr.due_for_ai(now_ms)
    texts = [{"why_wrong": "The analyst read the 1h RSI of 78 as exhaustion, but in a strong 4h trend with rising open interest "
                           "that was momentum, not a top. Price kept going and the would-be trade hit its trailing stop at +1.6R.",
              "misleading_variables": ["rsi_1h", "close_vs_ema20_atr"], "kind": "repeatable_error",
              "lesson": "In a strong 4h trend with rising open interest, a high 1h RSI alone is not a reason to veto a breakout."},
             {"why_wrong": "The approval leaned on the funding reset, but the setup fired into the prior-day high with thin volume; "
                           "it stopped out for a full loss.", "misleading_variables": ["funding_8h", "vol_ratio_15m"],
              "kind": "bad_luck", "lesson": None}]
    picked = {}
    for rv in due:
        picked.setdefault(rv["call"], rv)
    for rv, t in ((picked.get("skip"), texts[0]), (picked.get("take"), texts[1])):
        if rv is None:
            continue
        lid = mem.add_lesson("id_ai", t["lesson"], f"decision review: {rv['symbol'].split('/')[0]}") if t["lesson"] else None
        dr.store_ai(rv["id"], t, lid, now_ms - 3_600_000)
    from ..learning import Learner
    (out / "health.json").write_text(json.dumps({
        "server": {"checked": now_ms - 600_000, "healed": [], "problems": [], "disk_used_pct": 21.6, "mem_free_mb": 370},
        "desk": {"checked": now_ms - 300_000, "healed": [], "problems": []}}))
    (out / "changelog.jsonl").write_text("\n".join(json.dumps(e) for e in [
        {"ts": now_ms - 30 * 3_600_000, "kind": "heal", "what": "intraday: missed run restarted", "detail": {}, "undo": None},
        {"ts": now_ms - 50 * 3_600_000, "kind": "rule_auto_applied", "what": "Skip-rule #3: skip low-volume signal bars",
         "detail": {"gate": "passed"}, "undo": "uv run crypto-desk filters remove 3"},
        {"ts": now_ms - 8 * 3_600_000, "kind": "heal", "what": "id_ai: cancelled long ETH order (coin already held)", "detail": {}, "undo": None}]) + "\n")
    lr = Learner(j, out.parent).rollup(now_ms, mem, [])
    lr["news_calibration_30d"] = [{"severity": "2-3", "n": 41, "avg_abs_move_24h_pct": 1.9, "direction_right_pct": 54},
                                  {"severity": "4-5", "n": 9, "avg_abs_move_24h_pct": 3.4, "direction_right_pct": 67},
                                  {"severity": "6+", "n": 2, "avg_abs_move_24h_pct": 6.8, "direction_right_pct": 100}]
    lr["levels_30d"] = [{"strength": 1, "levels": 30, "touched": 14, "held": 6, "hold_rate_pct": 43},
                        {"strength": 2, "levels": 26, "touched": 12, "held": 7, "hold_rate_pct": 58},
                        {"strength": 3, "levels": 19, "touched": 10, "held": 8, "hold_rate_pct": 80}]
    lr["close_calls_7d"] = {"n": 23, "scored": 21, "would_have_worked": 8}
    (out / "learning.json").write_text(json.dumps(lr, default=str))
    for k in range(10):
        ts = now_ms - random.randint(2, 400) * 3_600_000
        act = random.choices(["hold", "tighten_stop", "exit"], [.75, .17, .08])[0]
        mem.record("id_ai", random.choice(["BTC", "ETH", "SOL"]), "manager", "manage_long", act, 45000,
                   {"action": act, "reasons": {"hold": "Structure intact, funding flat, no events ahead.",
                                               "tighten_stop": "Price reclaimed VWAP and OI is rising; stop moved under the 15m higher low.",
                                               "exit": "1h closed back below the swept level with OI dropping fast."}[act]}, ts=ts)
    j.commit()
    (out / "strategist").mkdir(exist_ok=True)
    (out / "strategist" / "2026-W49.json").write_text(json.dumps({
        "summary": "23 setups this week; failed-breakout longs in the Asia session lost 5 of 6, and both AI exits saved ~0.6R.",
        "closed_trades": 19, "shadow_scored": 61, "proposals": [{
            "id": 1, "title": "Skip failed-breakout longs in the Asia session", "status": "proposed",
            "rationale": "Thin liquidity during Asia makes sweeps of the 20-bar low continue rather than reverse.",
            "setups": ["id_failed_break"], "side": "long", "conditions": [{"field": "session", "op": "in", "value": ["asia"]}],
            "evidence": {"verdict": "helps", "periods": {"out_of_sample": "2024-01-01 to 2026-12-07"},
                         "out_of_sample": {"baseline": {"profit_factor": 0.87, "return_pct": -29.8},
                                           "with_rule": {"profit_factor": 0.91, "return_pct": -21.4}, "trades_removed_pct": 9.5}}}]}))
    (out / "filters.json").write_text(json.dumps({"active": [], "proposed": json.loads(
        (out / "strategist" / "2026-W49.json").read_text())["proposals"]}))
    (out / "news_hub.json").write_text(json.dumps({"updated": now_ms, "seen": [], "items": [
        {"title": "Bitcoin ETF assets plunge 21% in a week amid quantum, AI scare", "source": "The Block", "severity": 2,
         "direction": "negative", "coins": ["BTC"], "scored_ts": now_ms - 5 * 3_600_000},
        {"title": "NSA mulls restrictions on AI-powered cryptography research", "source": "Cointelegraph", "severity": 2,
         "direction": "negative", "coins": ["BTC", "ETH"], "scored_ts": now_ms - 9 * 3_600_000},
        {"title": "U.K.'s Lloyds Bank joins the FCA crypto asset register", "source": "CoinDesk", "severity": 1,
         "direction": "positive", "coins": ["BTC"], "scored_ts": now_ms - 2 * 3_600_000}]}))
    mk = {}
    for coin in ("BTC", "ETH", "SOL"):
        last = candles[coin][-1][4]
        b = _fake_brief(coin, last, None, "market_view", now_ms)
        b["last"], b["change_24h_pct"] = last, round((last / candles[coin][-96][4] - 1) * 100, 2)
        b["high_24h"], b["low_24h"] = max(c[2] for c in candles[coin][-96:]), min(c[3] for c in candles[coin][-96:])
        mk[coin] = b
    (out / "demo_markets.json").write_text(json.dumps(mk))
