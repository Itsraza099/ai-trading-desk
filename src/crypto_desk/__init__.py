"""crypto-desk: a PAPER-TRADING crypto futures desk. It never places real orders."""
from __future__ import annotations

import argparse
import json
import logging


def main(argv: list[str] | None = None):
    from .config import load_config

    ap = argparse.ArgumentParser(prog="crypto-desk", description="Paper-trading crypto desk (no real orders)")
    ap.add_argument("--config", default=None)
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run the desk loop")
    r.add_argument("--minutes", type=int, default=None, help="stop after N cycles (default: forever)")
    sub.add_parser("once", help="run one cycle and print the summary")
    sub.add_parser("scan", help="print scanner features and setups without trading")
    sub.add_parser("status", help="show accounts and open trades")
    b = sub.add_parser("backtest", help="replay history through scanner + risk + simulator (no AI, free)")
    b.add_argument("--start", default="2020-07-01", help="first trading day (history is downloaded free from Binance)")
    b.add_argument("--daily-filter", action="store_true", help="compare with/without the daily 200-day trend filter")
    bi = sub.add_parser("backtest-intraday", help="intraday swing setups (pre-registered), 15m decisions, free")
    bi.add_argument("--start", default="2020-07-01")
    d = sub.add_parser("backtest-daily", help="daily trend-following backtest (8 pre-declared variants, free)")
    d.add_argument("--start", default="2020-07-01")
    dd = sub.add_parser("daily", help="MAIN STRATEGY: daily trend paper account")
    dd.add_argument("action", choices=["run", "status", "reset-halt", "install-schedule", "uninstall-schedule"])
    dd.add_argument("--account", default=None, help="one daily account (default: all)")
    idd = sub.add_parser("intraday", help="intraday swing paper accounts (every 15 minutes)")
    idd.add_argument("action", choices=["run", "status", "reset-halt", "install-schedule", "uninstall-schedule"])
    idd.add_argument("--account", default=None)
    db_ = sub.add_parser("dashboard", help="local dashboard in your browser (127.0.0.1 only, read-only)")
    db_.add_argument("--port", type=int, default=8791)
    db_.add_argument("--demo", action="store_true", help="seeded fake data in a temp folder (clearly labelled DEMO)")
    db_.add_argument("--no-open", action="store_true")
    stg = sub.add_parser("strategist", help="weekly strategist: review the week, propose backtested rules")
    stg.add_argument("action", choices=["run", "regime-study"])
    flt = sub.add_parser("filters", help="skip-rules: list, approve, reject or remove")
    flt.add_argument("action", choices=["list", "approve", "reject", "remove"])
    flt.add_argument("id", nargs="?", type=int)
    sub.add_parser("alerts-test", help="send a sample alert to every configured channel")
    sub.add_parser("record", help="save open interest, taker flow, long/short and book depth (data only, every 15m)")
    sub.add_parser("watcher", help="real-time price watcher: paper fills, stops and targets the moment price gets there")
    sub.add_parser("watchdog", help="alert on Telegram if a scheduled job has missed its runs (read-only)")
    ai = sub.add_parser("ai", help="AI account: lessons, approvals, spend, track record")
    ai.add_argument("action", choices=["lessons", "approve", "reject", "spend", "accuracy", "test"])
    ai.add_argument("id", nargs="?", type=int)
    ai.add_argument("--intraday", action="store_true", help="the intraday AI account's lessons/record")
    sub.add_parser("telegram-chat-id", help="show your Telegram chat ID (message your bot first)")
    rs = sub.add_parser("reset-halt", help="clear a kill-switch halt for an account")
    rs.add_argument("account")
    a = ap.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    cfg = load_config(a.config)

    if a.cmd == "scan":
        from .feed import MarketFeed
        from .scanner import Scanner
        feed = MarketFeed(cfg.symbols, cfg.timeframes, cfg.raw.get("candle_limit", 300), cfg.exchange)
        sc = Scanner(cfg.scanner)
        for s in cfg.symbols:
            snap = feed.snapshot(s)
            setups = sc.scan(snap)
            f = setups[0].features if setups else None
            if f is None:
                from .scanner import compute_features
                f, _ = compute_features(snap)
            print(json.dumps({"symbol": s, "price": snap.last, "spread_bps": round(snap.spread_bps, 2),
                              "funding": snap.funding_rate, "oi": snap.open_interest,
                              "1h": f.get("1h"), "levels_1h": f.get("levels_1h"),
                              "setups": [(x.playbook, x.direction, x.score, x.reasons) for x in setups]},
                             indent=1, default=str))
        return

    if a.cmd == "backtest":
        from .backtest import run_backtest
        kw = dict(profiles=("standard",), entries=("limit",), daily_filters=(False, True)) if a.daily_filter else {}
        out = run_backtest(cfg, a.start, **kw)
        print((out / "summary.md").read_text())
        print(f"\nreports in {out}")
        return

    if a.cmd == "ai":
        return ai_cmd(cfg, a.action, a.id, a.intraday)

    if a.cmd == "telegram-chat-id":
        from .alerts import telegram_chat_ids
        try:
            ids = telegram_chat_ids()
        except RuntimeError as e:
            print(e)
            return
        if not ids:
            print("No messages found. Open your bot in Telegram, press Start or send it 'hi', then run this again.")
        for cid, name in ids:
            print(f"chat ID: {cid}   ({name})")
        if ids:
            print("Put it in .env as TELEGRAM_CHAT_ID=<the number above>")
        return

    if a.cmd == "alerts-test":
        from .alerts import Alerter
        al = Alerter(cfg.raw.get("alerts", {}))
        print("channels:", al.channels())
        print("result:", al.send("Test alert", "If you can read this, crypto-desk alerts work. (Paper trading only.)"))
        return

    if a.cmd == "record":
        from .recorder import run as record_run
        record_run(cfg.root)
        return

    if a.cmd == "watcher":
        from .watcher import main as wmain
        wmain(cfg)
        return

    if a.cmd == "watchdog":
        from .watchdog import check
        print(json.dumps(check(cfg)))
        return

    if a.cmd == "dashboard":
        import tempfile
        import time as _t
        from pathlib import Path as _P

        from .dashboard.server import serve
        data_dir = cfg.root / "data"
        if a.demo:
            from .dashboard.demo import seed
            data_dir = seed(_P(tempfile.mkdtemp(prefix="crypto-desk-demo-")), int(_t.time() * 1000))
        return serve(data_dir, cfg.raw, a.port, a.demo, not a.no_open)

    if a.cmd == "strategist":
        if a.action == "run":
            from .strategist import run as srun
            print(json.dumps(srun(cfg), indent=1, default=str))
        else:
            from .rule_lab import regime_study
            print(json.dumps(regime_study(cfg), indent=1, default=str))
        return

    if a.cmd == "filters":
        from .filters import FilterStore
        st = FilterStore(cfg.root / "data" / "filters.json")
        if a.action == "list":
            d = st.load()
            for k in ("active", "proposed"):
                print(k.upper())
                for r in d.get(k, []):
                    ev = (r.get("evidence") or {}).get("out_of_sample", {})
                    print(f"  #{r.get('id')} [{r.get('status')}] {r.get('title')}: {r.get('conditions')}"
                          + (f"  | out-of-sample PF {ev['baseline']['profit_factor']} -> {ev['with_rule']['profit_factor']}"
                             if ev else ""))
        elif a.id is None:
            print(f"usage: uv run crypto-desk filters {a.action} <id>")
        else:
            ok = {"approve": st.approve, "reject": st.reject, "remove": st.remove_active}[a.action](a.id)
            print(f"rule #{a.id} {a.action}d" if ok else f"no rule #{a.id} to {a.action}")
            if ok:
                from . import changelog
                changelog.log(cfg.root, f"rule_{a.action}d", f"Skip-rule #{a.id} {a.action}d by hand")
        return

    if a.cmd == "intraday":
        return intraday_cmd(cfg, a.action, a.account)

    if a.cmd == "daily":
        return daily_cmd(cfg, a.action, a.account)

    if a.cmd == "backtest-intraday":
        from .backtest import run_intraday_backtest
        out = run_intraday_backtest(cfg, a.start)
        print((out / "summary.md").read_text())
        print(f"\nreports in {out}")
        return

    if a.cmd == "backtest-daily":
        from .daily_trend import run_daily_backtest
        out = run_daily_backtest(cfg, a.start)
        print((out / "summary.md").read_text())
        print(f"\nreports in {out}")
        return

    from .desk import TradingDesk
    from .journal import Journal

    if a.cmd == "status":
        j = Journal(cfg.path("db"))
        for r_ in j.db.execute("SELECT * FROM accounts"):
            print(dict(r_))
        for t in j.trades(status="open"):
            print({k: t[k] for k in ("id", "account", "symbol", "side", "qty", "entry", "stop", "target", "liq")})
        return
    if a.cmd == "reset-halt":
        Journal(cfg.path("db")).reset_halt(a.account)
        print(f"halt cleared for {a.account}")
        return
    desk = TradingDesk(cfg)
    if a.cmd == "once":
        print(json.dumps(desk.cycle(), indent=1))
    else:
        desk.run(a.minutes)


def daily_cmd(cfg, action: str, account: str | None = None):
    import shutil
    import subprocess

    from .daily_desk import DailyDesk, plist_path, plist_xml

    if action == "install-schedule":
        uv = shutil.which("uv") or "/opt/homebrew/bin/uv"
        (cfg.root / "data" / "logs").mkdir(parents=True, exist_ok=True)
        p = plist_path()
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(plist_xml(cfg.root, uv))
        subprocess.run(["launchctl", "unload", str(p)], capture_output=True)
        r = subprocess.run(["launchctl", "load", str(p)], capture_output=True, text=True)
        print(f"installed {p} (runs every hour and at login; log: data/logs/daily.log)", r.stderr.strip())
        print("remove with: uv run crypto-desk daily uninstall-schedule")
        return
    if action == "uninstall-schedule":
        p = plist_path()
        subprocess.run(["launchctl", "unload", str(p)], capture_output=True)
        p.unlink(missing_ok=True)
        print(f"removed {p}")
        return
    from .daily_desk import HyperliquidSource, account_names, run_all

    src = HyperliquidSource()
    if action == "run":
        print(json.dumps(run_all(cfg, source=src), indent=1))
        _maybe_start_strategist(cfg)
    names = [account] if account else account_names(cfg)
    if action in ("run", "status"):
        for n in names:
            try:
                print(DailyDesk(cfg, source=src, account=n).status_text(), "\n")
            except Exception as e:  # noqa: BLE001 - a status hiccup must not look like a failed run
                print(f"[{n}] status unavailable right now: {type(e).__name__}\n")
    elif action == "reset-halt":
        if not account:
            print("say which account: uv run crypto-desk daily reset-halt --account <name>  (" + ", ".join(names) + ")")
            return
        DailyDesk(cfg, account=account).reset_halt()
        print(f"halt cleared for {account}; peak reset to current equity")


def ai_cmd(cfg, action: str, lesson_id: int | None, intraday: bool = False):
    from .ai.client import AIClient
    from .ai.memory import Memory
    mem = Memory(cfg.root / "data" / ("ai_memory_intraday.db" if intraday else "ai_memory.db"))
    if action == "lessons":
        rows = mem.lessons()
        if not rows:
            print("No lessons yet. The reviewer proposes one after each losing (or instructive) closed trade.")
        for r in rows:
            print(f"#{r['id']} [{r['status']}] {r['text']}" + (f"  | rule change: {r['rule_change']}" if r["rule_change"] else ""))
    elif action in ("approve", "reject"):
        if lesson_id is None:
            print(f"usage: uv run crypto-desk ai {action} <lesson id>")
        elif mem.set_lesson(lesson_id, "approved" if action == "approve" else "rejected"):
            print(f"lesson #{lesson_id} {action}d" + (" - the analyst will use it from the next decision"
                                                     if action == "approve" else ""))
        else:
            print(f"no lesson #{lesson_id}")
    elif action == "spend":
        print(json.dumps(AIClient(cfg.raw.get("ai", {}), cfg.root / "data" / "ai_usage.db").spend_summary(), indent=1))
    elif action == "test":
        return ai_live_test(cfg)
    elif action == "accuracy":
        print(json.dumps(mem.accuracy(), indent=1) if mem.accuracy() else "No scored decisions yet (scored after 7 days).")


def intraday_cmd(cfg, action: str, account: str | None):
    import shutil
    import subprocess

    from .daily_desk import plist_xml
    label = "com.cryptodesk.intraday"
    plist = __import__("pathlib").Path.home() / "Library" / "LaunchAgents" / f"{label}.plist"
    if action == "install-schedule":
        (cfg.root / "data" / "logs").mkdir(parents=True, exist_ok=True)
        plist.parent.mkdir(parents=True, exist_ok=True)
        plist.write_text(plist_xml(cfg.root, shutil.which("uv") or "/opt/homebrew/bin/uv", label,
                                   ("intraday", "run"), 900, "intraday.log"))
        subprocess.run(["launchctl", "unload", str(plist)], capture_output=True)
        subprocess.run(["launchctl", "load", str(plist)], capture_output=True)
        print(f"installed {plist} (every 15 minutes; log: data/logs/intraday.log)")
        print("remove with: uv run crypto-desk intraday uninstall-schedule")
        return
    if action == "uninstall-schedule":
        subprocess.run(["launchctl", "unload", str(plist)], capture_output=True)
        plist.unlink(missing_ok=True)
        print(f"removed {plist}")
        return
    from .intraday_desk import IntradayDesk, reset_halt
    if action == "reset-halt":
        if not account:
            print("usage: uv run crypto-desk intraday reset-halt --account <id_plain|id_ai|id_aggr>")
            return
        reset_halt(cfg, account)
        print(f"halt cleared for {account}")
        return
    if action == "run":
        from .watcher import catch_up, desk_lock
        with desk_lock(cfg.root):            # the real-time watcher waits while the run works on the accounts
            try:
                caught = catch_up(cfg, int(__import__("time").time() * 1000))
                if caught:
                    print("watcher was down; caught up from 1-minute candles:", caught)
            except Exception as e:  # noqa: BLE001
                print(f"watcher catch-up failed: {type(e).__name__}: {e}")
            desk = IntradayDesk(cfg)
            now_ms = int(__import__("time").time() * 1000)
            bar = now_ms // 900_000 * 900_000 - 900_000         # the latest closed 15m candle
            if desk._kv("last_full_bar") == bar:
                # this candle was already scanned (the watcher starts the run seconds after each close; the
                # timer is the fallback): run the live checks instead
                print(json.dumps(desk.live_cycle(now_ms), indent=1))
                return
            print(json.dumps(desk.cycle(), indent=1))
            desk._set("last_full_bar", bar)
        print(desk.status_text())
        return
    desk = IntradayDesk(cfg)
    if True:
        for s in cfg.symbols:
            try:
                desk.prices[s] = desk.feed.snapshot(s).last
            except Exception:  # noqa: BLE001
                pass
    print(desk.status_text())


def ai_live_test(cfg):
    """One real news screen (Haiku) + one real chart-analyst review (Sonnet) on live BTC data. Uses the cap."""
    from .ai.agents import AIDesk, chart_features
    from .ai.charts import intraday_set
    from .ai.client import AIClient
    from .ai.news import HeadlineFeed
    from .feed import MarketFeed
    from .planner import intraday_plan
    from .scanner import compute_features
    a = {**cfg.raw.get("ai", {}), "mode": "live"}
    client = AIClient(a, cfg.root / "data" / "ai_usage.db")
    desk = AIDesk(client, a.get("models") or {})
    before = client.spent_this_month()
    heads = HeadlineFeed(max_age_h=12).fetch()[:15]
    scored = desk.screen_headlines(heads)
    print(f"news screen: {len(heads)} headlines -> " + json.dumps([{k: x[k] for k in ("title", "severity", "direction")}
                                                                 for x in scored if x["severity"] >= 1], indent=1))
    after_news = client.spent_this_month()
    sym = cfg.symbols[0]
    snap = MarketFeed([sym], ["15m", "1h", "4h", "1d"], 400, cfg.exchange).snapshot(sym)
    f, frames = compute_features(snap)
    setup = {"symbol": sym, "direction": "long", "playbook": "id_failed_break", "score": 0.7, "features": f,
             "reasons": ["LIVE TEST: hypothetical long to exercise the analyst (not a real signal)"]}
    plan = intraday_plan(setup, "limit")
    closed = {tf: df.iloc[:-1] for tf, df in snap.candles.items()}
    feats = {"1h": chart_features(closed["1h"], closed["4h"]), "15m": {k: f["15m"].get(k) for k in ("close", "rsi", "ema20")}}
    ans = desk.intraday_review("BTC", "long", setup, {"entry": plan.entry, "stop": plan.stop, "tp1": plan.tp1}, feats,
                               intraday_set("BTC", closed), [], "(none yet)", "(none yet)")
    print("analyst:", json.dumps(ans, indent=1))
    end = client.spent_this_month()
    print(f"cost: news screen {after_news - before:.5f} USD, analyst {end - after_news:.5f} USD; "
          f"month so far {end:.4f} of {client.cap:.2f} USD")


def _maybe_start_strategist(cfg):
    """Monday 06:xx UTC: start the weekly strategist in the background (once per week)."""
    import subprocess
    import sys
    import time as _t
    from pathlib import Path as _P
    import os
    if os.environ.get("CRYPTO_DESK_STRATEGIST_TIMER"):   # the server runs it from its own systemd timer instead
        return
    now = _t.gmtime()
    marker = _P(cfg.root) / "data" / "strategist" / f"started-{_t.strftime('%G-W%V', now)}"
    if now.tm_wday != 0 or now.tm_hour < 6 or marker.exists() or (cfg.raw.get("ai") or {}).get("mode") != "live":
        return
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text("started")
    log = open(_P(cfg.root) / "data" / "logs" / "strategist.log", "a")
    subprocess.Popen([sys.executable, "-m", "crypto_desk", "strategist", "run"], cwd=str(cfg.root), stdout=log,
                     stderr=log, start_new_session=True)
