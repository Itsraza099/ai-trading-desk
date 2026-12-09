import numpy as np
import pandas as pd
import pytest

from crypto_desk.alerts import Alerter
from crypto_desk.daily_desk import DAY_MS, HOUR_MS, DailyDesk, Store, plist_xml

T0 = 1_796_428_800_000 - (1_796_428_800_000 % DAY_MS)   # a UTC midnight


class FakeSource:
    def __init__(self, closes: dict[str, list[float]], end_day_ms=T0):
        self.closes, self.end = closes, end_day_ms
        self.hourly: dict[str, pd.DataFrame] = {}
        self.funding: list[tuple[int, float]] = []
        self.mid = {c: v[-1] for c, v in closes.items()}

    @staticmethod
    def _df(rows):
        df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
        return df.set_index(pd.to_datetime(df["ts"], unit="ms", utc=True))

    def daily(self, symbol):
        c = np.asarray(self.closes[symbol.split("/")[0]], float)
        o = np.r_[c[0], c[:-1]]
        ts = self.end - (len(c) - 1) * DAY_MS + np.arange(len(c)) * DAY_MS
        # plus the still-forming candle for "today", which must be ignored
        rows = [[int(t), a, max(a, b) * 1.01, min(a, b) * 0.99, b, 1.0] for t, a, b in zip(ts, o, c)]
        rows.append([int(ts[-1] + DAY_MS), c[-1], c[-1], c[-1], c[-1] * 0.5, 1.0])
        return self._df(rows)

    def hourly_since(self, symbol, since):
        df = self.hourly.get(symbol.split("/")[0])
        return df[df["ts"] >= since] if df is not None else self._df([])

    def quote(self, symbol):
        m = self.mid[symbol.split("/")[0]]
        return m * 0.9999, m * 1.0001

    def funding_since(self, symbol, since):
        return [x for x in self.funding if x[0] >= since]


def desk(cfg, tmp_path, src):
    al = Alerter({"telegram": False, "email": False})
    return DailyDesk(cfg, source=src, alerter=al, store=Store(tmp_path / "d.db")), al


UP = list(100 * 1.003 ** np.arange(300))
DOWN = list(100 * 0.997 ** np.arange(300))


def test_first_run_buys_in_uptrend_and_ignores_forming_candle(cfg, tmp_path):
    src = FakeSource({"BTC": UP, "ETH": UP})
    d, al = desk(cfg, tmp_path, src)
    rep = d.run(T0 + DAY_MS + HOUR_MS)          # one hour after the last daily close
    assert rep["actions"] == ["BUY BTC", "BUY ETH"]
    st = d.store.load()
    b = st.sleeve("BTC")
    assert b.pos == 1 and b.qty > 0 and b.stop < b.entry and b.liq < b.stop
    assert st.cash < 200 and abs(rep["equity"] - 200) < 1   # only fees + spread lost
    assert any("BUY BTC" in s for s, _ in al.sent)
    # same day again: no new decision, no duplicate buy
    assert d.run(T0 + DAY_MS + 2 * HOUR_MS)["actions"] == []


def test_downtrend_stays_cash(cfg, tmp_path):
    d, _ = desk(cfg, tmp_path, FakeSource({"BTC": DOWN, "ETH": DOWN}))
    rep = d.run(T0 + DAY_MS + HOUR_MS)
    assert rep["actions"] == [] and rep["equity"] == 200


def test_stop_hit_sells_and_blocks_reentry(cfg, tmp_path):
    src = FakeSource({"BTC": UP, "ETH": UP})
    d, al = desk(cfg, tmp_path, src)
    t = T0 + DAY_MS + HOUR_MS
    d.run(t)
    stop = d.store.load().sleeve("BTC").stop
    src.hourly["BTC"] = FakeSource._df([[t + HOUR_MS, stop * 1.02, stop * 1.02, stop * 0.98, stop * 0.99, 1]])
    src.mid["BTC"] = stop * 0.99
    rep = d.run(t + 2 * HOUR_MS + 1)
    assert "SELL BTC (trailing stop hit)" in rep["actions"]
    st = d.store.load()
    assert st.sleeve("BTC").pos == 0 and st.sleeve("BTC").blocked == 1 and st.sleeve("ETH").pos == 1
    # next day: still in uptrend, but blocked until the signal switches off
    src.end += DAY_MS
    src.closes["BTC"] = UP + [UP[-1] * 1.003]
    src.closes["ETH"] = UP + [UP[-1] * 1.003]
    rep = d.run(t + DAY_MS + 1)
    assert "BUY BTC" not in rep["actions"]
    row = d.store.db.execute("SELECT reason, pnl FROM trades").fetchone()
    assert row["reason"] == "stop" and row["pnl"] < 0


def test_trend_end_sells_and_stop_ratchets(cfg, tmp_path):
    src = FakeSource({"BTC": UP, "ETH": UP})
    d, _ = desk(cfg, tmp_path, src)
    d.run(T0 + DAY_MS + HOUR_MS)
    # next day higher close -> stop moves up
    src.end += DAY_MS
    src.closes = {c: UP + [UP[-1] * 1.05] for c in ("BTC", "ETH")}
    src.mid = {c: UP[-1] * 1.05 for c in ("BTC", "ETH")}
    old = d.store.load().sleeve("BTC").stop
    rep = d.run(T0 + 2 * DAY_MS + HOUR_MS)
    assert "MOVE STOP BTC" in rep["actions"] and d.store.load().sleeve("BTC").stop > old
    # then a crash close below the 200-day average -> sell on the signal
    src.end += DAY_MS
    src.closes = {c: UP + [UP[-1] * 1.05, 50.0] for c in ("BTC", "ETH")}
    src.mid = {c: 50.0 for c in ("BTC", "ETH")}
    rep = d.run(T0 + 3 * DAY_MS + HOUR_MS)
    assert any(a.startswith("SELL BTC") for a in rep["actions"])


def test_funding_charged_to_longs(cfg, tmp_path):
    src = FakeSource({"BTC": UP, "ETH": UP})
    d, _ = desk(cfg, tmp_path, src)
    t = T0 + DAY_MS + HOUR_MS
    d.run(t)
    cash = d.store.load().cash
    src.funding = [(t + HOUR_MS, 0.001)]
    d.run(t + 2 * HOUR_MS)
    st = d.store.load()
    assert st.cash < cash and st.sleeve("BTC").funding > 0


def test_kill_switch_closes_all_and_halts(cfg, tmp_path):
    src = FakeSource({"BTC": UP, "ETH": UP})
    d, al = desk(cfg, tmp_path, src)
    t = T0 + DAY_MS + HOUR_MS
    d.run(t)
    st = d.store.load()
    st.peak = 400
    d.store.save(st)
    rep = d.run(t + HOUR_MS)
    assert any("KILL SWITCH" in a for a in rep["actions"])
    st = d.store.load()
    assert st.halted and not st.sleeve("BTC").pos and not st.sleeve("ETH").pos
    # halted: next day's buy signal is ignored
    src.end += DAY_MS
    assert d.run(t + DAY_MS)["actions"] == []
    d.reset_halt()
    assert not d.store.load().halted


def test_weekly_summary_on_new_week(cfg, tmp_path):
    src = FakeSource({"BTC": DOWN, "ETH": DOWN})
    d, al = desk(cfg, tmp_path, src)
    d.run(T0 + DAY_MS + HOUR_MS)
    n = len(al.sent)
    d.run(T0 + 8 * DAY_MS + HOUR_MS)
    assert len(al.sent) == n + 1 and "Weekly summary" in al.sent[-1][0]
    assert "CASH" in al.sent[-1][1] and "200-day average" in al.sent[-1][1]


def test_status_text(cfg, tmp_path):
    d, _ = desk(cfg, tmp_path, FakeSource({"BTC": UP, "ETH": DOWN}))
    d.run(T0 + DAY_MS + HOUR_MS)
    txt = d.status_text()
    assert "BTC: LONG" in txt and "ETH: CASH" in txt and "holding BTC" in txt


def test_alerter_reports_missing_config_without_values(monkeypatch):
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "secret-token-value")
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    al = Alerter({"telegram": True, "email": False})
    ch = al.channels()
    assert ch["telegram"] == "missing TELEGRAM_CHAT_ID" and ch["email"] == "off"
    assert al.send("x", "y") == {}          # nothing sent, nothing crashed
    assert "secret-token-value" not in str(ch)


def test_launchd_plist():
    from pathlib import Path
    x = plist_xml(Path("/tmp/crypto-desk"), "/opt/homebrew/bin/uv")
    assert "StartCalendarInterval" in x and "<integer>5</integer>" in x and "<string>daily</string>" in x and "/tmp/crypto-desk" in x


def test_telegram_chat_ids_parses_updates(monkeypatch):
    from crypto_desk import alerts

    class R:
        ok, status_code = True, 200

        def json(self):
            return {"result": [{"message": {"chat": {"id": 123456789, "first_name": "the owner"}}},
                               {"message": {"chat": {"id": 123456789, "first_name": "the owner"}}}]}

    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "t")
    monkeypatch.setattr(alerts.requests, "get", lambda *a, **k: R())
    assert alerts.telegram_chat_ids() == [("123456789", "the owner")]


def test_two_accounts_separate_state_and_one_combined_weekly_summary(cfg, tmp_path):
    from crypto_desk.daily_desk import account_names, run_all
    assert account_names(cfg) == ["main_sma200", "fast_sma50", "ai_sma200"]
    # sharp rebound: above the 50-day average, still below the 200-day
    c = list(100 * 0.997 ** np.arange(280)) + list(100 * 0.997 ** 279 * 1.01 ** np.arange(1, 21))
    src = FakeSource({"BTC": c, "ETH": c})
    al = Alerter({"telegram": False, "email": False})
    stores = {n: Store(tmp_path / f"{n}.db") for n in account_names(cfg)}
    rep = run_all(cfg, src, al, T0 + DAY_MS + HOUR_MS, stores)
    assert rep["main_sma200"]["actions"] == []                       # slow rule waits
    assert rep["fast_sma50"]["actions"] == ["BUY BTC", "BUY ETH"]    # fast rule buys the rebound
    assert rep["ai_sma200"]["actions"] == []
    assert stores["main_sma200"].load().sleeve("BTC").pos == 0
    assert stores["fast_sma50"].load().sleeve("BTC").pos == 1
    n = len(al.sent)
    run_all(cfg, src, al, T0 + 8 * DAY_MS + HOUR_MS, stores)
    weekly = [s for s in al.sent[n:] if "Weekly summary" in s[0]]
    assert len(weekly) == 1 and "[main_sma200]" in weekly[0][1] and "[fast_sma50]" in weekly[0][1]
    assert "50-day average" in weekly[0][1] and "holding BTC" in weekly[0][1]
    run_all(cfg, src, al, T0 + 8 * DAY_MS + 2 * HOUR_MS, stores)
    assert len([s for s in al.sent if "Weekly summary" in s[0]]) == 1   # once per week
