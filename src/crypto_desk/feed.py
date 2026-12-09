"""Milestone 1: market data feed from KuCoin futures PUBLIC endpoints (no keys).

This module only ever reads. It never creates an authenticated client and has
no code path that can place an order.
"""
from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import ccxt
import pandas as pd

log = logging.getLogger(__name__)

TF_MS = {"1m": 60_000, "5m": 300_000, "15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}


@dataclass
class MarketSpec:
    symbol: str
    contract_size: float      # smallest size step in base units (KuCoin BTC 0.001; Hyperliquid BTC 0.00001)
    tick_size: float
    maintenance_margin: float  # maintenance margin rate (Hyperliquid: half the initial margin at max leverage)
    max_leverage: float
    min_notional: float = 0.0  # minimum order value (Hyperliquid $10)
    unit_mult: float = 1.0     # exchange volume/OI/book units -> base units (KuCoin: contracts)


@dataclass
class Snapshot:
    symbol: str
    ts: int                                   # ms
    candles: dict[str, pd.DataFrame]          # tf -> OHLCV (closed + forming)
    last: float
    bid: float
    ask: float
    bid_size: float
    ask_size: float
    funding_rate: float | None
    next_funding_ts: int | None
    open_interest: float | None
    spec: MarketSpec
    errors: list[str] = field(default_factory=list)

    @property
    def mid(self) -> float:
        return (self.bid + self.ask) / 2

    @property
    def spread_bps(self) -> float:
        return (self.ask - self.bid) / self.mid * 1e4 if self.mid else 0.0


def ohlcv_frame(rows: list[list]) -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"])
    df["time"] = pd.to_datetime(df["ts"], unit="ms", utc=True)
    return df.set_index("time")


class MarketFeed:
    def __init__(self, symbols: list[str], timeframes: list[str], candle_limit: int = 300,
                 exchange_id: str = "kucoinfutures", retries: int = 3):
        # Public client only: no apiKey/secret is ever passed.
        self.ex: ccxt.Exchange = getattr(ccxt, exchange_id)({"enableRateLimit": True})
        self.symbols = symbols
        self.timeframes = timeframes
        self.limit = candle_limit
        self.retries = retries
        self.specs: dict[str, MarketSpec] = {}
        self.oi_history: dict[str, list[tuple[int, float]]] = {s: [] for s in symbols}

    def _call(self, fn, *a, **kw):
        delay = 1.0
        for i in range(self.retries):
            try:
                return fn(*a, **kw)
            except (ccxt.NetworkError, ccxt.ExchangeNotAvailable, ccxt.RequestTimeout) as e:
                if i == self.retries - 1:
                    raise
                log.warning("feed retry %s: %s", fn.__name__, e)
                time.sleep(delay)
                delay *= 2

    def load_specs(self) -> dict[str, MarketSpec]:
        markets = self._call(self.ex.load_markets)
        for s in self.symbols:
            m = markets[s]
            info = m.get("info", {})
            unit = float(m.get("contractSize") or 1)
            amt = float(m["precision"]["amount"] or 1)
            max_lev = float(info.get("maxLeverage") or (m["limits"]["leverage"] or {}).get("max") or 20)
            self.specs[s] = MarketSpec(
                symbol=s,
                contract_size=unit * amt,
                tick_size=float(info.get("tickSize") or m["precision"]["price"] or 0.01),
                maintenance_margin=float(info.get("maintainMargin") or 0.5 / max_lev),
                max_leverage=max_lev,
                min_notional=float((m["limits"].get("cost") or {}).get("min") or 0),
                unit_mult=unit,
            )
        return self.specs

    def fetch_candles(self, symbol: str, tf: str, limit: int) -> list[list]:
        """Latest `limit` candles. KuCoin returns at most 200 per call and, when asked for more,
        silently returns an OLD window, so page backwards in chunks of 200."""
        page = 200 if "kucoin" in self.ex.id else 1000
        rows = self._call(self.ex.fetch_ohlcv, symbol, tf, limit=min(limit, page))
        while rows and len(rows) < limit:
            need = min(page, limit - len(rows))
            since = rows[0][0] - need * TF_MS[tf]
            older = self._call(self.ex.fetch_ohlcv, symbol, tf, since=since, limit=need)
            older = [r for r in older if r[0] < rows[0][0]]
            if not older:
                break
            rows = older + rows
        return rows

    def snapshot(self, symbol: str) -> Snapshot:
        if not self.specs:
            self.load_specs()
        errors: list[str] = []
        candles: dict[str, pd.DataFrame] = {}
        now = int(time.time() * 1000)
        for tf in self.timeframes:
            rows = self.fetch_candles(symbol, tf, self.limit)
            # The desk treats the last row as the forming candle. Right after a candle closes (the run now starts
            # seconds after the close) a quiet coin may not have traded in the new candle yet: add a flat forming
            # row so the just-closed candle is read as closed.
            if rows and rows[-1][0] + TF_MS[tf] <= now:
                c = rows[-1][4]
                rows = rows + [[rows[-1][0] + TF_MS[tf], c, c, c, c, 0.0]]
            candles[tf] = ohlcv_frame(rows)
        ob = self._call(self.ex.fetch_order_book, symbol, limit=20)
        bid, bid_sz = ob["bids"][0] if ob["bids"] else (None, 0)
        ask, ask_sz = ob["asks"][0] if ob["asks"] else (None, 0)
        cs = self.specs[symbol].unit_mult
        funding = next_ts = oi = None
        try:
            fr = self._call(self.ex.fetch_funding_rate, symbol)
            funding, next_ts = fr.get("fundingRate"), fr.get("fundingTimestamp")
        except Exception as e:  # noqa: BLE001 - optional data
            errors.append(f"funding: {e}")
        try:
            o = self._call(self.ex.fetch_open_interest, symbol)
            oi = float(o["openInterestAmount"]) * cs  # contracts -> base units
            hist = self.oi_history[symbol]
            hist.append((int(o["timestamp"] or time.time() * 1000), oi))
            del hist[:-720]
        except Exception as e:  # noqa: BLE001
            errors.append(f"open_interest: {e}")
        last = float(candles[self.timeframes[0]]["close"].iloc[-1])
        # Candle volume may be in contracts (KuCoin); convert to base units.
        for df in candles.values():
            df["volume"] = df["volume"] * cs
        return Snapshot(
            symbol=symbol, ts=int(time.time() * 1000), candles=candles, last=last,
            bid=float(bid or last), ask=float(ask or last),
            bid_size=float(bid_sz) * cs, ask_size=float(ask_sz) * cs,
            funding_rate=funding, next_funding_ts=next_ts, open_interest=oi,
            spec=self.specs[symbol], errors=errors,
        )

    def oi_change(self, symbol: str, minutes: int = 60) -> float | None:
        """Fractional OI change over the window, from this process's own polling history."""
        hist = self.oi_history.get(symbol) or []
        if len(hist) < 2:
            return None
        now_ts, now_oi = hist[-1]
        past = [v for t, v in hist if t <= now_ts - minutes * 60_000]
        base = past[-1] if past else hist[0][1]
        return (now_oi - base) / base if base else None


class CrossVenue:
    """Free public funding + open interest from other exchanges, used as a crowding filter.

    Each venue reports OI in its own units, so we average the per-venue fractional OI change.
    Any venue that fails is skipped for that cycle.
    """

    def __init__(self, venues: list[str], symbols: list[str]):
        self.ex = {v: getattr(ccxt, v)({"enableRateLimit": True, "timeout": 10_000}) for v in venues}
        self.hist: dict[tuple[str, str], list[tuple[int, float]]] = {}

    def extras(self, symbol: str, now_ms: int | None = None) -> dict:
        now_ms = now_ms or int(time.time() * 1000)
        funds, changes, venues = [], [], {}
        symbol = symbol.split("/")[0] + "/USDT:USDT"   # reference venues all list USDT perps
        for name, ex in self.ex.items():
            v = {}
            try:
                v["funding"] = float(ex.fetch_funding_rate(symbol)["fundingRate"])
                funds.append(v["funding"])
            except Exception as e:  # noqa: BLE001
                log.debug("crossvenue funding %s: %s", name, e)
            try:
                oi = float(ex.fetch_open_interest(symbol)["openInterestAmount"])
                h = self.hist.setdefault((name, symbol), [])
                h.append((now_ms, oi))
                del h[:-240]
                past = [x for t, x in h if t <= now_ms - 3_600_000]
                if past:
                    v["oi_change_1h"] = (oi - past[-1]) / past[-1]
                    changes.append(v["oi_change_1h"])
            except Exception as e:  # noqa: BLE001
                log.debug("crossvenue oi %s: %s", name, e)
            venues[name] = v
        out: dict = {"venues": venues}
        if funds:
            out["xfunding"] = sum(funds) / len(funds)
        if changes:
            out["xoi_change_1h"] = sum(changes) / len(changes)
        return out
