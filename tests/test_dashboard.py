import json
import time

import pytest
from starlette.testclient import TestClient

from crypto_desk.dashboard.data import Data, ro
from crypto_desk.dashboard.demo import seed
from crypto_desk.dashboard.server import create_app


@pytest.fixture(scope="module")
def demo_dir(tmp_path_factory):
    return seed(tmp_path_factory.mktemp("demo"), int(time.time() * 1000))


def test_empty_data_dir_is_fine(tmp_path, cfg):
    d = Data(tmp_path, cfg.raw).overview()
    assert len(d["accounts"]) == 7 and all(a["equity"] == 200 for a in d["accounts"])
    assert all(j["status"] == "idle" for j in d["heartbeat"])
    assert Data(tmp_path, cfg.raw).decisions() == [] and Data(tmp_path, cfg.raw).scorecard()["vetoes"] == 0


def test_read_only_connection(demo_dir):
    db = ro(demo_dir / "intraday.db")
    with pytest.raises(Exception):
        db.execute("DELETE FROM trades")


def test_demo_overview_decisions_scorecard(demo_dir, cfg):
    D = Data(demo_dir, cfg.raw)
    ov = D.overview()
    ids = [a["id"] for a in ov["accounts"]]
    assert ids == ["id_plain", "id_ai", "id_aggr", "id_range", "main_sma200", "fast_sma50", "ai_sma200"]
    assert ov["equity"]["id_plain"] and ov["equity"]["hold_btc"] and ov["ai"]["spent"] > 0
    dec = D.decisions()
    assert dec and dec[0]["ts"] >= dec[-1]["ts"]
    vetoed = [c for c in dec if c["kind"] == "intraday" and c["ai"] and c["ai"]["verdict"] == "veto"]
    assert vetoed and all(c["ai_trade"]["outcome"] == "rejected_ai" for c in vetoed)
    sc = D.scorecard()
    assert sc["vetoes"] == len({(c["coin"], c["ts"]) for c in vetoed}) or sc["vetoes"] >= len(vetoed)
    assert sc["net_value"] == pytest.approx(sc["losses_avoided"] - sc["winners_blocked"] - sc["ai_cost"], abs=0.01)
    assert sc["accounts"]["id_plain"]["trades"] > sc["accounts"]["id_ai"]["trades"]


def test_api_and_chart_image_guard(demo_dir, cfg):
    c = TestClient(create_app(demo_dir, cfg.raw, demo=True))
    assert c.get("/").status_code == 200
    ov = c.get("/api/overview").json()
    assert ov["demo"] is True and ov["coins"] == ["BTC", "ETH", "SOL", "BNB", "DOGE"]
    assert c.get("/api/chart?coin=SOL&tf=15m").json()["candles"]
    ch = c.get("/api/chart?coin=BTC&tf=1h").json()
    assert ch["candles"] and "markers" in ch and "ghosts" in ch
    assert c.get("/api/chart?coin=XRP&tf=1h").status_code == 400
    assert c.get("/charts/..%2F.env").status_code == 404
    assert c.get("/charts/does_not_exist.png").status_code == 404
    assert c.get("/static/vendor/lightweight-charts.standalone.production.js").status_code == 200
    assert json.dumps(c.get("/api/scorecard").json())


def test_v2_endpoints_on_demo(demo_dir, cfg):
    c = TestClient(create_app(demo_dir, cfg.raw, demo=True))
    nodes = {n["id"]: n for n in c.get("/api/agents").json()["nodes"]}
    assert {"news", "scanner", "brief", "analyst", "challenger", "risk", "executor", "manager", "reviewer", "strategist"} <= set(nodes)
    assert nodes["executor"]["summary"] != "No orders yet"  # demo has orders, even without order events
    assert "0.2" not in nodes["risk"]["summary"] or " at " in nodes["risk"]["summary"]
    m = c.get("/api/markets").json()
    assert set(m) >= {"BTC", "ETH", "SOL"} and "positioning" in m["BTC"]
    for period in ("1d", "1w", "1m", "all"):
        an = c.get(f"/api/analytics?period={period}").json()
        assert an["period"] == period and {"id_plain", "id_ai"} <= set(an["accounts"])
    an = c.get("/api/analytics?period=all").json()
    assert an["equity"]["id_plain"] and an["r_values"]["id_plain"] and an["daily"]["id_plain"]
    assert "groups" in c.get("/api/shadow").json()
    assert "regime_rules" in c.get("/api/filters").json()
    trades = c.get("/api/trades").json()
    assert trades
    t = c.get(f"/api/trade/{trades[0]['id']}").json()
    assert t["trade"]["id"] == trades[0]["id"] and len(t["window"]) == 2
    assert {"r", "risk_usd", "fees", "half_taken", "review", "experimental"} <= set(t)
    ai_t = next(x for x in trades if x["account"] == "id_ai")
    assert c.get(f"/api/trade/{ai_t['id']}").json()["calls"]          # AI trades carry the agents' calls
    su = c.get("/api/setups?limit=30").json()
    assert su and len(su) <= 30 and all("accounts" in r for r in su)
    assert any(a.get("trade_id") for r in su for a in r["accounts"].values())
    assert "levels" in {n["id"] for n in c.get("/api/agents").json()["nodes"]}
    le = c.get("/api/learning").json()
    assert le["stages"] and le["recent"] and "levels_30d" in le["rollup"] and le["changes"] and "server" in le["health"]
    assert any(r.get("reviews") for r in c.get("/api/setups?limit=60").json())
    w = c.get(f"/api/candles?coin={t['coin']}&tf=15m&since={t['window'][0]}&until={t['window'][1]}").json()
    assert w["candles"] and all(t["window"][0] <= x[0] <= t["window"][1] for x in w["candles"])
    assert c.get("/api/trade/999999").status_code in (404, 200)
    assert c.get("/classic").status_code == 200


def test_v2_endpoints_on_empty_dir(tmp_path, cfg):
    from crypto_desk.dashboard.data import DataV2
    D = DataV2(tmp_path, cfg.raw)
    assert D.trades() == [] and D.shadow()["groups"] == [] and D.setups() == []
    assert D.learning()["stages"] == [] and D.learning()["changes"] == []
    nodes = {n["id"]: n for n in D.agents()["nodes"]}
    assert nodes["executor"]["summary"] == "No orders yet" and nodes["risk"]["summary"] == "No decisions yet"
    an = D.analytics("all")
    assert an["accounts"]["id_plain"]["trades"] == 0


def test_start_balance_follows_config(tmp_path, cfg):
    cfg.raw["intraday"]["starting_balance"] = 2000
    cfg.raw["daily"]["starting_balance"] = 2000
    d = Data(tmp_path, cfg.raw).overview()
    assert all(a["start"] == 2000 and a["equity"] == 2000 and a["pnl"] == 0 for a in d["accounts"])


def test_risk_panel_uses_each_accounts_own_profile(tmp_path):
    from crypto_desk.dashboard.data import Data
    cfg = {"risk_profiles": {"intraday_standard": {"daily_loss_stop": 0.03, "kill_switch_drawdown": 0.15, "max_leverage": 5},
                             "intraday_aggr": {"daily_loss_stop": 0.03, "kill_switch_drawdown": 0.35, "max_leverage": 10}},
           "intraday": {"accounts": {"id_plain": {"risk_profile": "intraday_standard"},
                                     "id_aggr": {"risk_profile": "intraday_aggr"}}}}
    import sqlite3
    db = sqlite3.connect(tmp_path / "intraday.db")
    db.executescript("CREATE TABLE accounts(name TEXT, balance REAL, peak_equity REAL, day_start_equity REAL);"
                     "CREATE TABLE equity(account TEXT, ts INT, equity REAL);"
                     "CREATE TABLE trades(account TEXT, qty REAL, entry REAL, status TEXT);"
                     "INSERT INTO accounts VALUES('id_plain',2000,2000,2000),('id_aggr',2000,2000,2000);")
    db.commit(); db.close()
    d = Data.__new__(Data)
    d.cfg = cfg
    def _db(name):
        c = sqlite3.connect(tmp_path / name)
        c.row_factory = sqlite3.Row
        return c
    d.db = _db
    rows = {r["account"]: r for r in d.risk()}
    assert rows["id_plain"]["max_lev"] == 5 and rows["id_plain"]["kill_at"] == 1700
    assert rows["id_aggr"]["max_lev"] == 10 and rows["id_aggr"]["kill_at"] == 1300


def test_candles_refresh_fetches_only_new_bars_and_merges():
    from crypto_desk.dashboard.server import Candles

    class FakeEx:
        def __init__(self):
            self.calls = []

        def fetch_ohlcv(self, sym, tf, since=None, limit=None):
            self.calls.append((since, limit))
            if since is None:
                return [[t, 1, 1, 1, 1, 1] for t in range(0, 10)]
            return [[t, 2, 2, 2, 2, 2] for t in range(since, 12)]

    c = Candles({"BTC": "BTC/USDC:USDC"})
    c.ex = FakeEx()
    first = c.get("BTC", "15m")
    assert len(first) == 10 and c.ex.calls == [(None, 1000)]
    rows = c._refresh("BTC", "15m")
    assert c.ex.calls[-1] == (7, 50)                      # only the last few bars are re-fetched
    assert [r[0] for r in rows] == list(range(12))       # merged, sorted, no duplicates
    assert rows[8][4] == 2 and rows[6][4] == 1           # newer copy of a bar replaces the old one
    assert c.get("BTC", "15m") is rows                   # served from memory


def test_static_assets_gzipped_and_cached(tmp_path):
    from starlette.testclient import TestClient

    from crypto_desk.dashboard import server
    assets = server.STATIC / "app" / "assets"
    js = next(assets.glob("*.js"), None) if assets.exists() else None
    if js is None:
        return
    client = TestClient(server.create_app(tmp_path, {}, demo=False))
    r = client.get(f"/static/app/assets/{js.name}", headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200 and r.headers.get("content-encoding") == "gzip"
    assert "immutable" in r.headers.get("cache-control", "")


def test_history_falls_back_to_binance_beyond_hyperliquid(monkeypatch):
    from crypto_desk.dashboard.server import Candles

    class FakeEx:
        def fetch_ohlcv(self, sym, tf, since=None, limit=None):
            return [[t, 1, 1, 1, 1, 1] for t in range(10_000 * 900_000, 10_005 * 900_000, 900_000)]  # HL: only 5 recent bars

    c = Candles({"BTC": "BTC/USDC:USDC"})
    c.ex = FakeEx()
    monkeypatch.setattr(Candles, "_binance", staticmethod(
        lambda coin, tf, end, limit: [[t, 2, 2, 2, 2, 2] for t in range(end // 900_000 * 900_000 - (limit - 1) * 900_000, end, 900_000)]))
    r = c.history("BTC", "15m", 10_005 * 900_000, 100)
    ts = [x[0] for x in r["candles"]]
    assert r["source"] == "hyperliquid+binance" and len(ts) == 100 and ts == sorted(ts) and len(set(ts)) == 100
    assert ts[-1] == 10_004 * 900_000 and r["candles"][-1][4] == 1 and r["candles"][0][4] == 2


def test_bnb_and_doge_charts_are_served(tmp_path):
    from starlette.testclient import TestClient

    from crypto_desk.dashboard import server
    cfg = {"venues": {"hyperliquid": {"symbols": ["BTC/USDC:USDC"]}}, "intraday": {"extra_symbols": ["DOGE/USDC:USDC"]}}
    client = TestClient(server.create_app(tmp_path, cfg, demo=False))
    assert client.get("/api/chart?coin=XRP&tf=15m").status_code == 400
    assert client.get("/api/history?coin=DOGE&tf=1d&before=0").status_code != 400


def test_api_now_demo_has_radar_levels_and_summary(demo_dir, cfg):
    c = TestClient(create_app(demo_dir, cfg.raw, demo=True))
    j = c.get("/api/now").json()
    assert "summary" in j, j
    assert j["summary"] and {r["coin"] for r in j["radar"]} >= {"BTC", "ETH"}
    btc = next(r for r in j["radar"] if r["coin"] == "BTC")
    assert "levels" in btc and set(btc["levels"]) >= {"support", "resistance", "range"}
    assert isinstance(j["close_calls"], list)
