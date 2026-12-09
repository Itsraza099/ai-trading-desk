import sqlite3

import pytest

from crypto_desk.recorder import Recorder, book_depth


def test_book_depth_and_imbalance():
    ob = {"bids": [[99.9, 2.0], [99.2, 1.0], [98.0, 5.0]], "asks": [[100.1, 1.0], [100.8, 1.0], [102.0, 9.0]]}
    d = book_depth(ob)
    assert d["bid_depth_0.5pct"] == 2.0 and d["ask_depth_0.5pct"] == 1.0
    assert d["bid_depth_1pct"] == 3.0 and d["ask_depth_1pct"] == 2.0
    assert d["book_bid_share_1pct"] == pytest.approx(0.6)
    assert book_depth({"bids": [], "asks": []}) == {}


class FakeHL:
    def publicPostInfo(self, _):
        u = [{"name": c} for c in ("BTC", "ETH", "SOL", "BNB", "DOGE")]
        return [{"universe": u}, [{"funding": "0.00001", "openInterest": "100", "premium": "0", "markPx": "50",
                                    "dayNtlVlm": "1e9"}] * 5]

    def fetch_order_book(self, _):
        return {"bids": [[49.9, 1.0]], "asks": [[50.1, 1.0]]}


class FakeBN:
    def fapiDataGetTakerlongshortRatio(self, kw):
        return [{"timestamp": 900_000, "buyVol": "10", "sellVol": "7"}]

    def fapiDataGetOpenInterestHist(self, kw):
        return [{"timestamp": 900_000, "sumOpenInterest": "5", "sumOpenInterestValue": "250"}]

    def fapiDataGetGlobalLongShortAccountRatio(self, kw):
        return [{"timestamp": 900_000, "longShortRatio": "2.0"}]

    def fapiPublicGetPremiumIndex(self, kw):
        return {"lastFundingRate": "0.0001", "markPrice": "50"}


class Broken:
    def fetch_open_interest(self, _):
        raise RuntimeError("venue down")

    def fetch_funding_rate(self, _):
        raise RuntimeError("venue down")


def test_record_writes_rows_and_survives_a_failing_venue(tmp_path):
    db = tmp_path / "rec.db"
    r = Recorder(db, {"hyperliquid": FakeHL(), "binanceusdm": FakeBN(), "bybit": Broken(), "okx": Broken()})
    out = r.record(now_ms=1_000_000)
    assert out["rows"] > 0 and len(out["errors"]) == 10         # bybit + okx for 5 coins
    rows = dict(((s, src, f), v) for _, s, src, f, v in sqlite3.connect(db).execute("SELECT * FROM obs"))
    assert rows[("BTC", "binance", "taker_buy_vol")] == 10 and rows[("SOL", "hyperliquid", "oi_coins")] == 100
    assert rows[("ETH", "hyperliquid", "book_bid_share_1pct")] == pytest.approx(0.5)
    r2 = Recorder(db, {"hyperliquid": FakeHL(), "binanceusdm": FakeBN(), "bybit": Broken(), "okx": Broken()})
    r2.record(now_ms=1_000_000)                                 # same period again: overwritten, not duplicated
    n = sqlite3.connect(db).execute("SELECT COUNT(*) FROM obs").fetchone()[0]
    assert n == out["rows"]


def test_news_reactions_filled_from_marks(tmp_path):
    from crypto_desk.ai.news import NewsArchive
    H = 3_600_000
    a = NewsArchive(tmp_path / "news_archive.db")
    a.add([{"title": "Bitcoin exchange halts withdrawals", "source": "CoinDesk", "tier": 2, "ts": 0, "severity": 7,
            "scale": 10, "direction": "negative", "coins": ["BTC"]}], now_ms=0)
    r = Recorder(tmp_path / "rec.db", {"hyperliquid": FakeHL(), "binanceusdm": FakeBN(), "bybit": Broken(), "okx": Broken()})
    r.record(now_ms=0)
    r.record(now_ms=H)
    rows = sorted(a.db.execute("SELECT coin, horizon_h, price FROM reaction").fetchall())
    assert rows == [("BTC", 0, 50.0), ("BTC", 1, 50.0)]
