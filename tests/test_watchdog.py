import sqlite3

from crypto_desk.watchdog import check


class Rec:
    def __init__(self):
        self.sent = []

    def send(self, subject, body):
        self.sent.append(subject)
        return {}


def _equity(path, ts):
    db = sqlite3.connect(path)
    db.execute("CREATE TABLE IF NOT EXISTS equity (ts INTEGER, account TEXT, equity REAL, balance REAL, open_positions INTEGER)")
    db.execute("INSERT INTO equity (ts, account, equity) VALUES (?, 'id_plain', 2000)", (ts,))
    db.commit()


def test_alerts_once_per_outage_then_recovery(cfg, tmp_path):
    cfg.raw["health"] = {"self_heal": False}      # no real systemctl calls (e.g. on a Linux CI runner)
    (tmp_path / "data").mkdir()
    now = 1_796_700_000_000
    _equity(tmp_path / "data" / "intraday.db", now - 60 * 60_000)        # last intraday run 60 min ago: late
    db = sqlite3.connect(tmp_path / "data" / "daily.db")
    db.execute("CREATE TABLE equity (ts INTEGER, equity REAL, hold_btc REAL)")
    db.execute("INSERT INTO equity VALUES (?, 2000, 2000)", (now - 10 * 60_000,))
    db.commit()
    al = Rec()
    r = check(cfg, al, now)
    assert al.sent == ["intraday job missed"] and r["alerts"] == ["intraday: missed"]
    check(cfg, al, now + 30 * 60_000)                                     # still down: no repeat
    assert al.sent == ["intraday job missed"]
    _equity(tmp_path / "data" / "intraday.db", now + 50 * 60_000)
    check(cfg, al, now + 55 * 60_000)
    assert al.sent[-1] == "intraday job back"


def test_server_heals_missed_job_failed_unit_and_dashboard(tmp_path):
    from crypto_desk import changelog
    from crypto_desk.health import check_server, load
    calls = []

    def sh(cmd):
        calls.append(" ".join(cmd))
        if "list-units" in cmd:
            return 0, "crypto-desk-record.service loaded failed failed record"
        if "is-active" in cmd:
            return 3, "inactive"
        if "list-unit-files" in cmd:
            return 0, "crypto-desk-watcher.service enabled enabled"
        return 0, ""
    up = iter([False, True])
    st = check_server(tmp_path, ["intraday"], {}, sh=sh, http_ok=lambda u: next(up, True),
                      ai_spend={"cap": 10, "spent": 9.5})
    assert any("start --no-block crypto-desk-intraday.service" in c for c in calls)
    assert any("enable --now crypto-desk-intraday.timer" in c for c in calls)
    assert any("reset-failed crypto-desk-record.service" in c for c in calls)
    assert any("restart crypto-desk-dashboard" in c for c in calls)
    assert len(st["healed"]) == 4 and any("watcher" in h for h in st["healed"]) and any("AI budget" in p for p in st["problems"])
    assert load(tmp_path)["server"]["healed"] and changelog.read(tmp_path)[0]["kind"] == "heal"


def test_desk_check_cancels_orphans_and_flags_unsafe(tmp_path):
    from crypto_desk.health import check_desk
    from crypto_desk.simulator import Account, Order, Position
    a = Account("id_ai", 1000.0)
    a.positions.append(Position("id_ai", "BTC/USDC:USDC", "long", 0.01, 50000, 5, 100, 49000, None, 40000, 0, 0.1))
    a.positions.append(Position("id_ai", "BTC/USDC:USDC", "long", 0.01, 50000, 5, 100, 0, None, 40000, 0, 0.1))
    a.orders.append(Order("id_ai", "BTC/USDC:USDC", "long", 0.01, 5, 49500, 49000, None, 0.01, 0, 10**13))
    a.orders.append(Order("id_ai", "ETH/USDC:USDC", "long", 0.1, 5, 1100, 1090, None, 0.01, 0, 5))
    r = check_desk({"id_ai": a}, 10**12, tmp_path)
    assert a.orders == [] and len(r["healed"]) == 2
    assert any("two open positions" in p for p in r["problems"]) and any("no valid stop" in p for p in r["problems"])
