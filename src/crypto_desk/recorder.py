"""Market recorder: saves positioning and order-flow data every 15 minutes for future backtests.

Data only. Nothing here trades or feeds the live desk. Public endpoints, no keys.

Why: the free history has no open interest, taker buy/sell flow (CVD), long/short ratios or order-book depth,
so setups built on them can't be tested (docs/backtests/2026-12-08-setup-lab-summary.md). Recording them
now makes those tests possible in a few months.

Stored in data/market_record.db, table obs(ts, symbol, source, field, value): one row per measurement.
`ts` is the data's own timestamp where the venue gives one (Binance 15m periods), otherwise the run time
floored to 15 minutes. Re-recording the same ts overwrites, so overlapping fetches fill gaps safely.

Sources per coin (BTC, ETH, SOL):
  hyperliquid  funding, open interest, premium, mark price, 24h notional volume; book depth within
               0.5% / 1% of mid on each side and the bid share of that depth (imbalance)
  binance      taker buy / sell volume per 15m (CVD = running sum of buy - sell), open interest (coins and
               USD), global long/short account ratio, last funding rate
  bybit, okx   open interest and funding (cross-venue view)
"""
from __future__ import annotations

import logging
import sqlite3
import time
from pathlib import Path

import ccxt

log = logging.getLogger(__name__)
COINS = ("BTC", "ETH", "SOL", "BNB", "DOGE")
Q = 15 * 60_000

SCHEMA = """CREATE TABLE IF NOT EXISTS obs (ts INTEGER NOT NULL, symbol TEXT NOT NULL, source TEXT NOT NULL,
            field TEXT NOT NULL, value REAL, PRIMARY KEY (ts, symbol, source, field));
            CREATE INDEX IF NOT EXISTS obs_sym_field ON obs(symbol, field, ts);"""


def book_depth(ob: dict) -> dict:
    """Depth (in coins) within 0.5% and 1% of mid, per side, and the bid share of the 1% depth."""
    if not ob.get("bids") or not ob.get("asks"):
        return {}
    mid = (ob["bids"][0][0] + ob["asks"][0][0]) / 2
    out = {"book_spread_bps": (ob["asks"][0][0] - ob["bids"][0][0]) / mid * 1e4}
    for pct in (0.5, 1.0):
        lo, hi = mid * (1 - pct / 100), mid * (1 + pct / 100)
        b = sum(q for p, q, *_ in ob["bids"] if p >= lo)
        a = sum(q for p, q, *_ in ob["asks"] if p <= hi)
        out[f"bid_depth_{pct:g}pct"], out[f"ask_depth_{pct:g}pct"] = b, a
        if pct == 1.0 and a + b > 0:
            out["book_bid_share_1pct"] = b / (a + b)
    return out


class Recorder:
    def __init__(self, db_path: Path, exchanges: dict | None = None):
        self.db = sqlite3.connect(db_path)
        self.db.executescript(SCHEMA)
        self.ex = exchanges or {n: getattr(ccxt, n)({"enableRateLimit": True, "timeout": 10_000})
                                for n in ("hyperliquid", "binanceusdm", "bybit", "okx")}
        self.rows: list[tuple] = []
        self.errors: list[str] = []
        self.news_archive = Path(db_path).parent / "news_archive.db"

    def put(self, ts: int, symbol: str, source: str, fields: dict):
        for k, v in fields.items():
            if v is None:
                continue
            try:
                self.rows.append((int(ts), symbol, source, k, float(v)))
            except (TypeError, ValueError):
                continue

    def _try(self, what: str, fn):
        try:
            fn()
        except Exception as e:  # noqa: BLE001  one failing source must not stop the others
            self.errors.append(f"{what}: {type(e).__name__}: {str(e)[:120]}")
            log.warning("recorder %s failed: %s", what, e)

    def record(self, now_ms: int | None = None) -> dict:
        now = ((now_ms or int(time.time() * 1000)) // Q) * Q
        self._try("hyperliquid ctx", lambda: self._hl_ctx(now))
        for c in COINS:
            self._try(f"hyperliquid book {c}", lambda c=c: self.put(
                now, c, "hyperliquid", book_depth(self.ex["hyperliquid"].fetch_order_book(f"{c}/USDC:USDC"))))
            self._try(f"binance {c}", lambda c=c: self._binance(c, now))
            for v in ("bybit", "okx"):
                self._try(f"{v} {c}", lambda c=c, v=v: self._cross(v, c, now))
        with self.db:
            self.db.executemany("INSERT OR REPLACE INTO obs VALUES (?,?,?,?,?)", self.rows)
        marks = {sym: v for (_, sym, src, k, v) in self.rows if src == "hyperliquid" and k == "mark"}
        n, self.rows = len(self.rows), []
        out = {"ts": now, "rows": n, "errors": self.errors}
        if self.news_archive and self.news_archive.exists() and marks:
            self._try("news reactions", lambda: out.update(news_reactions=self._fill_news(marks, now)))
        return out

    def _fill_news(self, marks: dict, now: int) -> int:
        """Price of BTC and each affected coin 0/1/4/24h after every archived headline (ai/news.py NewsArchive)."""
        from .ai.news import NewsArchive
        return NewsArchive(self.news_archive).fill(marks, now, COINS)

    def _hl_ctx(self, now: int):
        meta, ctxs = self.ex["hyperliquid"].publicPostInfo({"type": "metaAndAssetCtxs"})
        names = [u["name"] for u in meta["universe"]]
        for c in COINS:
            x = ctxs[names.index(c)]
            self.put(now, c, "hyperliquid", {"funding_1h": x.get("funding"), "oi_coins": x.get("openInterest"),
                                             "premium": x.get("premium"), "mark": x.get("markPx"),
                                             "volume_24h_usd": x.get("dayNtlVlm")})

    def _binance(self, c: str, now: int):
        bn, sym = self.ex["binanceusdm"], f"{c}USDT"
        for r in bn.fapiDataGetTakerlongshortRatio({"symbol": sym, "period": "15m", "limit": 4}):
            self.put(r["timestamp"], c, "binance", {"taker_buy_vol": r["buyVol"], "taker_sell_vol": r["sellVol"]})
        for r in bn.fapiDataGetOpenInterestHist({"symbol": sym, "period": "15m", "limit": 4}):
            self.put(r["timestamp"], c, "binance", {"oi_coins": r["sumOpenInterest"], "oi_usd": r["sumOpenInterestValue"]})
        for r in bn.fapiDataGetGlobalLongShortAccountRatio({"symbol": sym, "period": "15m", "limit": 4}):
            self.put(r["timestamp"], c, "binance", {"long_short_ratio": r["longShortRatio"]})
        p = bn.fapiPublicGetPremiumIndex({"symbol": sym})
        self.put(now, c, "binance", {"funding_8h": p.get("lastFundingRate"), "mark": p.get("markPrice")})

    def _cross(self, venue: str, c: str, now: int):
        ex, sym = self.ex[venue], f"{c}/USDT:USDT"
        self.put(now, c, venue, {"oi": ex.fetch_open_interest(sym).get("openInterestAmount"),
                                 "funding": ex.fetch_funding_rate(sym).get("fundingRate")})


def run(root: Path) -> dict:
    out = Recorder(root / "data" / "market_record.db").record()
    print(f"recorded {out['rows']} values at {time.strftime('%Y-%m-%d %H:%M', time.gmtime(out['ts'] / 1000))} UTC"
          + (f"; {len(out['errors'])} source(s) failed: " + " | ".join(out["errors"]) if out["errors"] else ""))
    return out
