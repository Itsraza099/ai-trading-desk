"""Local dashboard server. Binds 127.0.0.1 only. Read-only: JSON from the SQLite files + live public candles."""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.middleware.gzip import GZipMiddleware
from starlette.concurrency import run_in_threadpool
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Mount, Route
from starlette.staticfiles import StaticFiles

from .data import Data, DataV2

STATIC = Path(__file__).parent / "static"


class CachedStatic(StaticFiles):
    """Built assets have content hashes in their names, so the browser may keep them forever."""

    async def get_response(self, path, scope):
        resp = await super().get_response(path, scope)
        if "/assets/" in "/" + path and resp.status_code == 200:
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp
TF_LIMIT = {"15m": 1000, "1h": 500, "4h": 400, "1d": 300}   # 15m: a week, for the close-calls scan
TF_MS = {"15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}
BINANCE_TF = {"15m": "15m", "1h": "1h", "4h": "4h", "1d": "1d"}


class Candles:
    """Hyperliquid public candles. A background thread keeps every coin/timeframe fresh (fetching only the
    newest bars), so chart requests are served from memory and never wait on the
    exchange (15m bars every 30s, 1h every 60s, 4h every 3 min). In demo mode, the seeded fake series."""

    # seconds between refreshes per timeframe: ~17 small requests a minute in total, well inside
    # Hyperliquid's per-IP limit, which the trading bot on this server shares
    REFRESH_S = {"15m": 30, "1h": 60, "4h": 180, "1d": 300}
    MAX_AGE_S = 300    # older than this (refresher stalled): fetch inline before answering

    def __init__(self, symbols: dict[str, str], demo_file: Path | None = None):
        self.symbols, self.demo = symbols, demo_file
        self.cache: dict = {}
        self.lock = threading.Lock()
        self.ex_lock = threading.Lock()
        self.ex = None
        self.started = False
        self.hist: dict = {}

    def _ex(self):
        with self.ex_lock:
            if self.ex is None:
                import ccxt
                ex = ccxt.hyperliquid({"enableRateLimit": True, "timeout": 15_000})
                ex.load_markets()          # the slow part (~8s): done once, at startup
                self.ex = ex
            return self.ex

    def start(self) -> None:
        """Warm the exchange connection and keep all candles fresh in the background."""
        if self.demo or self.started:
            return
        self.started = True

        def loop():
            while True:
                for tf in TF_LIMIT:
                    for coin in self.symbols:
                        with self.lock:
                            hit = self.cache.get((coin, tf))
                        if hit and time.time() - hit[0] < self.REFRESH_S[tf] - 2:
                            continue
                        try:
                            self._refresh(coin, tf)
                        except Exception:  # noqa: BLE001 - keep serving the last good copy
                            pass
                time.sleep(5)
        threading.Thread(target=loop, daemon=True, name="candles").start()

    def window(self, coin: str, tf: str, since: int, until: int) -> list:
        if self.demo:
            return [c for c in self._demo(coin, tf, all_rows=True) if since <= c[0] <= until]
        key = (coin, tf, since // 900_000)
        with self.lock:
            hit = self.cache.get(key)
            if hit and time.time() - hit[0] < 60:
                return hit[1]
        rows = [c for c in self._ex().fetch_ohlcv(self.symbols[coin], tf, since=since, limit=500) if c[0] <= until]
        with self.lock:
            self.cache[key] = (time.time(), rows)
        return rows

    def get(self, coin: str, tf: str) -> list:
        if self.demo:
            return self._demo(coin, tf)
        with self.lock:
            hit = self.cache.get((coin, tf))
        if hit and time.time() - hit[0] < self.MAX_AGE_S:
            return hit[1]
        return self._refresh(coin, tf)

    def history(self, coin: str, tf: str, before: int, limit: int = 1000) -> dict:
        """Up to `limit` candles strictly older than `before` (ms), for scrolling the chart back.
        Hyperliquid serves only its most recent ~5000 candles per timeframe; anything older comes from
        Binance USD-M futures (public klines, same coin vs USDT: prices differ from Hyperliquid by a few
        hundredths of a percent). Pages wholly in the past never change, so they are cached for good."""
        limit = max(50, min(int(limit), 1500))
        step = TF_MS[tf]
        if self.demo:
            rows = [c for c in self._demo(coin, tf, all_rows=True) if c[0] < before]
            return {"candles": rows[-limit:], "source": "demo", "done": len(rows) <= limit}
        key = ("hist", coin, tf, before, limit)
        with self.lock:
            hit = self.hist.get(key)
        if hit:
            return hit
        rows, source = [], "hyperliquid"
        try:
            since = before - limit * step
            rows = [c for c in self._ex().fetch_ohlcv(self.symbols[coin], tf, since=since, limit=limit) if c[0] < before]
        except Exception:  # noqa: BLE001 - fall through to Binance
            rows = []
        first = rows[0][0] if rows else before
        if len(rows) < limit * 0.9 and first - step >= 0:
            older = self._binance(coin, tf, end=first - 1, limit=limit - len(rows))
            if older:
                rows = older + rows
                source = "binance" if len(older) == len(rows) else "hyperliquid+binance"
        out = {"candles": rows, "source": source, "done": not rows}
        if rows and before < time.time() * 1000 - 2 * step:
            with self.lock:
                if len(self.hist) > 600:
                    self.hist.pop(next(iter(self.hist)))
                self.hist[key] = out
        return out

    @staticmethod
    def _binance(coin: str, tf: str, end: int, limit: int) -> list:
        import requests  # (ccxt dependency) honours the system's CA settings, like the exchange calls
        url = (f"https://fapi.binance.com/fapi/v1/klines?symbol={coin}USDT&interval={BINANCE_TF[tf]}"
               f"&endTime={int(end)}&limit={max(1, min(int(limit), 1500))}")
        try:
            r = requests.get(url, timeout=15)
            r.raise_for_status()
            data = r.json()
        except Exception:  # noqa: BLE001
            return []
        return [[int(k[0]), float(k[1]), float(k[2]), float(k[3]), float(k[4]), float(k[5])] for k in data]

    def _refresh(self, coin: str, tf: str) -> list:
        """Full fetch the first time; afterwards only the last few bars, merged by timestamp."""
        with self.lock:
            hit = self.cache.get((coin, tf))
        limit = TF_LIMIT.get(tf, 300)
        ex = self._ex()
        if hit and hit[1]:
            new = ex.fetch_ohlcv(self.symbols[coin], tf, since=hit[1][-3][0] if len(hit[1]) > 2 else hit[1][0][0], limit=50)
            merged = {r[0]: r for r in hit[1]}
            merged.update({r[0]: r for r in new})
            rows = [merged[k] for k in sorted(merged)][-limit:]
        else:
            rows = ex.fetch_ohlcv(self.symbols[coin], tf, limit=limit)
        with self.lock:
            self.cache[(coin, tf)] = (time.time(), rows)
        return rows

    def _demo(self, coin: str, tf: str, all_rows: bool = False) -> list:
        rows = json.loads(self.demo.read_text())[coin]
        k = {"15m": 1, "1h": 4, "4h": 16, "1d": 96}[tf]
        out = []
        for i in range(0, len(rows) - k + 1, k):
            g = rows[i:i + k]
            out.append([g[0][0], g[0][1], max(x[2] for x in g), min(x[3] for x in g), g[-1][4], sum(x[5] for x in g)])
        return out if all_rows else out[-TF_LIMIT[tf]:]


class Markets:
    """Per-coin market brief for the dashboard (same builder the agents use), cached 60s."""

    def __init__(self, cfg_raw: dict, symbols: list[str], demo_file: Path | None = None):
        self.cfg, self.symbols, self.demo = cfg_raw, symbols, demo_file
        self.lock = threading.Lock()
        self.hit = (0.0, None)
        self.builder = None
        self.feed = None

    def get(self, data: DataV2) -> dict:
        """Serve the cached brief; when it is over 60s old, refresh it in the background and serve
        the stale copy meanwhile, so only the very first request waits on the exchange."""
        with self.lock:
            ts, out = self.hit
            stale = out is None or time.time() - ts >= 60
            start = stale and out is not None and not getattr(self, "busy", False)
            if start:
                self.busy = True
        if out is None:
            return self._refresh(data)
        if start:
            threading.Thread(target=self._refresh, args=(data,), daemon=True).start()
        return out

    def warm(self, data: DataV2) -> None:
        threading.Thread(target=self._refresh, args=(data,), daemon=True).start()

    def _refresh(self, data: DataV2) -> dict:
        try:
            out = self._build(data)
            with self.lock:
                self.hit = (time.time(), out)
            return out
        finally:
            self.busy = False

    def _build(self, data: DataV2) -> dict:
        if self.demo:
            return json.loads((self.demo.parent / "demo_markets.json").read_text())
        from ..context import ContextBuilder
        from ..feed import MarketFeed
        with self.lock:
            if self.builder is None:
                v = self.cfg.get("venues", {}).get(self.cfg.get("venue", "hyperliquid"), {})
                self.builder = ContextBuilder(self.cfg)
                self.feed = MarketFeed(self.symbols, ["15m", "1h", "4h", "1d"], 400, v.get("exchange", "hyperliquid"))
        snaps = {}
        for sym in self.symbols:
            try:
                snaps[sym] = self.feed.snapshot(sym)
            except Exception:  # noqa: BLE001
                pass
        return data.markets(self.builder, snaps)


def create_app(data_dir: Path, cfg_raw: dict, demo: bool = False) -> Starlette:
    coins = {s.split("/")[0]: s for s in (cfg_raw.get("venues", {}).get(cfg_raw.get("venue", "hyperliquid"), {})
                                          .get("symbols") or ["BTC/USDC:USDC", "ETH/USDC:USDC"])}
    chart_coins = {**coins, **{s.split("/")[0]: s for s in (cfg_raw.get("intraday") or {}).get("extra_symbols") or []}}
    candles = Candles(chart_coins, (data_dir / "demo_candles.json") if demo else None)
    from .live import Now
    now_view = Now(candles, list(chart_coins), cfg_raw, data_dir)
    markets = Markets(cfg_raw, list(coins.values()), (data_dir / "demo_candles.json") if demo else None)

    def data() -> DataV2:
        return DataV2(data_dir, cfg_raw)

    if not demo and not os.environ.get("PYTEST_CURRENT_TEST"):
        markets.warm(data())  # fetch the first brief while the browser is still opening
        candles.start()       # warm the exchange connection; keep all chart candles fresh in memory

    async def index(request):
        app_index = STATIC / "app" / "index.html"
        return FileResponse(app_index if app_index.exists() else STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    async def classic(request):
        return FileResponse(STATIC / "index.html")

    def j(fn):
        async def handler(request):
            try:
                # run in a worker thread: exchange fetches must never block the event loop
                return JSONResponse(await run_in_threadpool(fn, request))
            except Exception as e:  # noqa: BLE001 - surface in the UI, never crash the server
                return JSONResponse({"error": type(e).__name__, "detail": str(e)[:200]}, status_code=500)
        return handler

    def replay_candles(request):  # sync: Starlette runs it in a worker thread
        coin = request.query_params.get("coin", "BTC").upper()
        tf = request.query_params.get("tf", "15m")
        if coin not in chart_coins or tf not in TF_LIMIT:
            return JSONResponse({"error": "bad coin/timeframe"}, status_code=400)
        since, until = int(request.query_params.get("since", 0)), int(request.query_params.get("until", 0))
        try:
            return JSONResponse({"candles": candles.window(coin, tf, since, until)})
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"candles": [], "error": type(e).__name__})

    def history(request):  # sync: Starlette runs it in a worker thread
        coin = request.query_params.get("coin", "BTC").upper()
        tf = request.query_params.get("tf", "15m")
        if coin not in chart_coins or tf not in TF_MS:
            return JSONResponse({"error": "bad coin/timeframe"}, status_code=400)
        before = int(request.query_params.get("before", 0) or 0)
        limit = int(request.query_params.get("limit", 1000) or 1000)
        try:
            return JSONResponse(candles.history(coin, tf, before, limit))
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"candles": [], "done": False, "error": type(e).__name__})

    def overview(request):  # sync: Starlette runs it in a worker thread
        d = data().overview()
        d["demo"] = demo
        d["coins"] = list(chart_coins)
        return JSONResponse(d)

    def decisions(request):  # sync: Starlette runs it in a worker thread
        return JSONResponse(data().decisions(int(request.query_params.get("limit", 60))))

    def scorecard(request):  # sync: Starlette runs it in a worker thread
        return JSONResponse(data().scorecard())

    def chart(request):  # sync: Starlette runs it in a worker thread
        coin = request.query_params.get("coin", "BTC").upper()
        tf = request.query_params.get("tf", "15m")
        if coin not in chart_coins or tf not in TF_LIMIT:
            return JSONResponse({"error": "bad coin/timeframe"}, status_code=400)
        try:
            rows = candles.get(coin, tf)
            err = None
        except Exception as e:  # noqa: BLE001 - show it in the UI instead of a 500
            rows, err = [], type(e).__name__
        return JSONResponse({"coin": coin, "tf": tf, "candles": rows, "error": err, **data().chart_overlays(coin)})

    async def chart_image(request):
        name = request.path_params["name"]
        if not re.fullmatch(r"[A-Za-z0-9_\-]+\.png", name):
            return Response(status_code=404)
        p = data_dir / "charts" / name
        return FileResponse(p) if p.exists() else Response(status_code=404)

    def trade(request):
        t = data().trade(int(request.path_params["tid"]))
        return t or {"error": "not found"}

    return Starlette(routes=[
        Route("/", index),
        Route("/classic", classic),
        Route("/api/agents", j(lambda r: data().agents())),
        Route("/api/markets", j(lambda r: markets.get(data()))),
        Route("/api/analytics", j(lambda r: data().analytics(r.query_params.get("period", "all")))),
        Route("/api/shadow", j(lambda r: data().shadow())),
        Route("/api/filters", j(lambda r: data().filters())),
        Route("/api/trades", j(lambda r: data().trades(int(r.query_params.get("limit", 300))))),
        Route("/api/learning", j(lambda r: data().learning())),
        Route("/api/setups", j(lambda r: data().setups(int(r.query_params.get("limit", 120))))),
        Route("/api/trade/{tid:int}", j(trade)),
        Route("/api/candles", replay_candles),
        Route("/api/history", history),
        Route("/api/now", j(lambda r: now_view.get(data()))),
        Route("/api/overview", overview),
        Route("/api/decisions", decisions),
        Route("/api/scorecard", scorecard),
        Route("/api/chart", chart),
        Route("/charts/{name}", chart_image),
        Mount("/static", CachedStatic(directory=STATIC), name="static"),
    ], middleware=[Middleware(GZipMiddleware, minimum_size=1000)])


def serve(data_dir: Path, cfg_raw: dict, port: int = 8791, demo: bool = False, open_browser: bool = True):
    import webbrowser

    import uvicorn
    app = create_app(data_dir, cfg_raw, demo)
    url = f"http://127.0.0.1:{port}/"
    if open_browser:
        threading.Timer(1.0, lambda: webbrowser.open(url)).start()
    print(f"crypto-desk dashboard{' (DEMO DATA)' if demo else ''}: {url}  (Ctrl-C to stop)")
    uvicorn.run(app, host="127.0.0.1", port=port, log_level="warning")
