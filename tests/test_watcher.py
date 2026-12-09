import json

from crypto_desk.journal import Journal
from crypto_desk.simulator import Account, PaperExchange
from crypto_desk.watcher import Watcher, catch_up, desk_lock

M = 60_000


class Rec:
    def __init__(self):
        self.sent = []

    def send(self, subject, body):
        self.sent.append(subject)
        return {}


def _setup(cfg, tmp_path):
    j = Journal(tmp_path / "data" / "intraday.db")
    w = Watcher(cfg, journal=j, alerter=Rec())
    sim = PaperExchange()
    a = Account("id_plain", 200.0)
    sim.place_limit(a, "BTC/USDC:USDC", "short", 0.01, 5, 50_000, 50_500, None, 0.0125, 0, 10,
                    max_hold_h=24, trail_mult=2.0, trail_atr=300, playbook="id_flush", tp1=49_000, tp1_frac=0.5)
    w._set("orders:id_plain", [o.__dict__ for o in a.orders])
    w._set("last15:BTC/USDC:USDC", 0)
    j.db.commit()
    return w, j


def test_watcher_fills_takes_first_target_and_stops_in_real_time(cfg, tmp_path):
    (tmp_path / "data").mkdir(exist_ok=True)
    w, j = _setup(cfg, tmp_path)
    assert w._kv("orders:id_plain")
    w.refresh_levels()
    t0 = 15 * M                                                    # the 15m replay covered up to 0 + 15 min
    assert not w.on_trade("BTC/USDC:USDC", 49_900, t0 + 1000)
    assert w.on_trade("BTC/USDC:USDC", 50_010, t0 + 2000)          # crosses the short limit at 50,000
    w.drain(t0 + 4000, backfill=lambda *a: [])
    tr = j.trades("id_plain")
    assert tr and tr[0]["status"] == "open" and w.alert.sent[-1].startswith("[id_plain] FILLED SHORT BTC")
    assert w._kv("tick_until:BTC/USDC:USDC") == t0 + 3000
    w.on_trade("BTC/USDC:USDC", 48_990, t0 + 9000)                 # first target: half off, stop to break-even
    w.drain(t0 + 11_000, backfill=lambda *a: [])
    assert any("FIRST TARGET" in s for s in w.alert.sent)
    w.on_trade("BTC/USDC:USDC", 50_050, t0 + 20_000)               # back through break-even: closed
    w.drain(t0 + 22_000, backfill=lambda *a: [])
    tr = j.trades("id_plain")
    assert tr[0]["status"] == "closed" and any("CLOSED SHORT BTC" in s for s in w.alert.sent)
    assert w._kv("watcher_reviews")                                # the 15m run adds the AI review later


def test_gap_is_backfilled_and_lock_is_respected(cfg, tmp_path):
    (tmp_path / "data").mkdir(exist_ok=True)
    w, j = _setup(cfg, tmp_path)
    calls = []

    def bf(coin, start, end):
        calls.append((coin, start, end))
        return [[start + i * M, 49_800, 50_200, 49_700, 49_900] for i in range((end - start) // M)] if coin == "BTC" else []
    w.on_trade("BTC/USDC:USDC", 49_900, 20 * M + 5000)
    with desk_lock(cfg.root):
        assert w.drain(20 * M + 7000, backfill=bf) is None          # the 15m run holds the lock: wait
    w.drain(20 * M + 7000, backfill=bf)
    assert ("BTC", 15 * M, 20 * M) in calls                          # 5 minutes since the replay: backfilled
    assert j.trades("id_plain")[0]["status"] == "open"               # filled inside the backfilled minutes
    j.db.execute("UPDATE kv SET v=? WHERE k='tick_until:BTC/USDC:USDC'", (json.dumps(31 * M),))
    j.db.commit()
    out = catch_up(cfg, 47 * M, backfill=bf)                         # watcher down: the run catches up to 45 min
    assert json.loads(j.db.execute("SELECT v FROM kv WHERE k='tick_until:BTC/USDC:USDC'").fetchone()[0]) == 45 * M
    assert isinstance(out, list)


def _with_position(cfg, tmp_path, now_ms, with_order=False):
    (tmp_path / "data").mkdir(exist_ok=True)
    j = Journal(tmp_path / "data" / "intraday.db")
    w = Watcher(cfg, journal=j, alerter=Rec())
    a = j.load_account("id_plain", 200.0)
    a.day_key = __import__("time").strftime("%Y-%m-%d", __import__("time").gmtime(now_ms / 1000))
    a.week_key = __import__("crypto_desk.risk", fromlist=["_iso_week"])._iso_week(
        __import__("datetime").datetime.fromtimestamp(now_ms / 1000, __import__("datetime").timezone.utc))
    a.peak_equity = a.day_start_equity = a.week_start_equity = 200.0
    sim = PaperExchange()
    pos = sim.open(a, "BTC/USDC:USDC", "long", 0.01, 5, 44_000, None, 50_000, 50_000, 0.0125, now_ms - M)
    j.open_trade(pos, "id_flush", None)
    j.save_account(a, "intraday_standard")
    if with_order:
        sim.place_limit(a, "ETH/USDC:USDC", "long", 0.01, 5, 1000, 990, None, 0.0125, now_ms - M, 10)
    w._set("orders:id_plain", [o.__dict__ for o in a.orders])
    w._set("tick_until:BTC/USDC:USDC", now_ms - 10_000)
    j.db.commit()
    w.refresh_levels()
    return w, j


def test_kill_switch_acts_on_live_equity(cfg, tmp_path):
    now = 1_796_800_000_000
    w, j = _with_position(cfg, tmp_path, now)
    assert w.on_trade("BTC/USDC:USDC", 45_000, now - 5000)          # equity ~150: 25% below peak (kill at 15%)
    w.drain(now, backfill=lambda *a: [])
    assert any("KILL SWITCH" in s for s in w.alert.sent)
    assert j.trades("id_plain")[0]["exit_reason"] == "kill_switch"
    assert j.load_account("id_plain", 200).halted


def test_daily_loss_stop_cancels_resting_entries_and_liquidation_warning(cfg, tmp_path):
    now = 1_796_800_000_000
    w, j = _with_position(cfg, tmp_path, now, with_order=True)
    assert w.on_trade("BTC/USDC:USDC", 49_200, now - 5000)          # -8 USD = -4% today (stop at 3%)
    w.drain(now, backfill=lambda *a: [])
    assert any("DAILY LOSS STOP" in s for s in w.alert.sent) and not w._kv("orders:id_plain")
    assert j.trades("id_plain")[0]["status"] == "open"              # positions keep their own stops
    n = len(w.alert.sent)
    w.on_trade("BTC/USDC:USDC", 49_100, now + 5000)
    w.drain(now + 10_000, backfill=lambda *a: [])
    assert len(w.alert.sent) == n                                    # flagged once per day
    w.on_trade("BTC/USDC:USDC", 43_900, now + 15_000)               # through the stop: closed, then kill switch
    w.drain(now + 20_000, backfill=lambda *a: [])
    assert j.trades("id_plain")[0]["exit_reason"] == "stop" and any("KILL SWITCH" in s for s in w.alert.sent)


def test_schedule_starts_a_run_at_each_close_and_live_checks_between(cfg, tmp_path):
    (tmp_path / "data").mkdir(exist_ok=True)
    w = Watcher(cfg, journal=Journal(tmp_path / "data" / "intraday.db"), alerter=Rec())
    ok = lambda: True
    t = 1_796_800_200 // 900 * 900 + 2.0                             # 2 s after a 15m close
    assert w.schedule(t, ok) is None                                 # waits close_delay_s (5 s)
    assert w.schedule(t + 4, ok) == "full"
    assert w.schedule(t + 30, ok) is None
    assert w.schedule(t + 130, ok) == "live"
    assert w.schedule(t + 200, ok) is None
    assert w.schedule(t + 900 + 5, ok) == "full"
