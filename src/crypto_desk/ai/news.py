"""Headline-only news feed for the News Scout. Defensive: it can block buys or trigger an early exit.

Sources (config `ai.news.sources`): RSS feeds of major outlets, regulators and exchanges, plus CryptoPanic's
"important" filter if CRYPTOPANIC_TOKEN is in .env. Titles only. No social posts, no individual accounts.

Severity is 0-10 (8 Dec 2026, the owner: "the severity of the news should weigh the outcome"). The News Scout scores
scope, surprise and category; the desk then checks confirmation: a tier-1 source (regulator, government agency,
exchange status page) or the same story in a second outlet. Unconfirmed headlines count 2 points less.
  effective >= 4 -> block new trades AGAINST the news on the affected coins (12h; 24h at 6+)
  effective >= 6 -> also close open trades against it, and halve the size of every new trade for 24h
  (daily desk, longs only: >= 4 blocks buys 24h, >= 7 exits and blocks 48h)
Every screened headline is kept in data/news_archive.db; the recorder adds the price 1h/4h/24h later so the
real impact of each kind of news can be measured.
"""
from __future__ import annotations

import logging
import re
import time
from calendar import timegm
from pathlib import Path

import feedparser
import requests

from ..config import secret

log = logging.getLogger(__name__)
HOUR_MS = 3_600_000

STATUS_WORDS = (r"\b(outage|degraded|incident|investigating|halt(ed|s)?|suspend(ed)?|paused|disabled|unavailable|"
                r"delayed|withdrawals?)\b")
STATUS_NOISE = r"\b(scheduled|maintenance|upcoming|migration|listing|delisting)\b"
DEFAULT_SOURCES = [
    {"name": "SEC", "url": "https://www.sec.gov/news/pressreleases.rss", "tier": 1},
    {"name": "CFTC", "url": "https://www.cftc.gov/RSS/RSSGP/rssgp.xml", "tier": 1},
    {"name": "FCA", "url": "https://www.fca.org.uk/news/rss.xml", "tier": 1},
    {"name": "CoinDesk", "url": "https://www.coindesk.com/arc/outboundfeeds/rss/", "tier": 2},
    {"name": "Cointelegraph", "url": "https://cointelegraph.com/rss", "tier": 2},
    {"name": "The Block", "url": "https://www.theblock.co/rss.xml", "tier": 2},
    {"name": "Decrypt", "url": "https://decrypt.co/feed", "tier": 2},
    # 8 Dec 2026: government/security and venue sources (the 2 Dec quantum crash started with a US agency advisory;
    # CISA publishes the joint NSA/CISA statements). NSA's own RSS is empty and Treasury's is gone (checked 8 Dec).
    {"name": "CISA", "url": "https://www.cisa.gov/news.xml", "tier": 1},
    {"name": "NIST", "url": "https://www.nist.gov/news-events/news/rss.xml", "tier": 1},
    {"name": "Federal Reserve", "url": "https://www.federalreserve.gov/feeds/press_all.xml", "tier": 1,
     "match": r"\b(FOMC|monetary policy|federal funds|interest rates?|discount rate|emergency|liquidity|stablecoins?|"
              r"crypto\w*|digital assets?)\b"},
    {"name": "Coinbase status", "url": "https://status.coinbase.com/history.rss", "tier": 1, "match": STATUS_WORDS,
     "exclude": STATUS_NOISE},
    {"name": "Kraken status", "url": "https://status.kraken.com/history.rss", "tier": 1, "match": STATUS_WORDS,
     "exclude": STATUS_NOISE},
]
# Crypto-specific words only: regulator feeds carry lots of unrelated news, so "SEC" alone doesn't qualify.
CRYPTO_WORDS = re.compile(r"\b(bitcoin|btc|ether(eum)?|eth|crypto\w*|stablecoins?|binance|coinbase|hyperliquid|"
                          r"defi|tether|usdc|digital assets?|blockchain|quantum|encryption|cryptograph\w*)\b", re.I)


def _norm(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", t.lower())


class HeadlineFeed:
    def __init__(self, sources: list[dict] | None = None, max_age_h: float = 6, timeout: float = 6,
                 enabled: bool = True):
        self.enabled = enabled
        self.sources = DEFAULT_SOURCES if sources is None else sources
        self.max_age_ms = int(max_age_h * HOUR_MS)
        self.timeout = timeout

    def fetch(self, now_ms: int | None = None) -> list[dict]:
        now_ms = now_ms or int(time.time() * 1000)
        items = []
        if not self.enabled:
            return items
        for s in self.sources:
            try:
                r = requests.get(s["url"], timeout=self.timeout, headers={"User-Agent": "crypto-desk-paper/0.1"})
                feed = feedparser.parse(r.content)
            except requests.RequestException as e:
                log.debug("news source %s failed: %s", s["name"], type(e).__name__)
                continue
            for e in feed.entries[:40]:
                ts = timegm(e.published_parsed) * 1000 if getattr(e, "published_parsed", None) else now_ms
                if now_ms - ts > self.max_age_ms:
                    continue
                items.append({"title": e.get("title", "").strip(), "source": s["name"], "tier": s.get("tier", 2),
                              "ts": ts, "url": e.get("link", ""), "match": s.get("match"), "exclude": s.get("exclude")})
        token = secret("CRYPTOPANIC_TOKEN")
        if token:
            try:
                r = requests.get("https://cryptopanic.com/api/v1/posts/",
                                 params={"auth_token": token, "filter": "important", "currencies": "BTC,ETH",
                                         "kind": "news", "public": "true"}, timeout=self.timeout)
                for p in (r.json().get("results") or [])[:40] if r.ok else []:
                    items.append({"title": p.get("title", ""), "source": (p.get("source") or {}).get("title", "CryptoPanic"),
                                  "tier": 2, "ts": now_ms, "url": p.get("url", "")})
            except (requests.RequestException, ValueError) as e:
                log.debug("cryptopanic failed: %s", type(e).__name__)
        return prefilter(items)


def prefilter(items: list[dict]) -> list[dict]:
    """Crypto-relevant headlines only (regulator feeds carry lots of unrelated news), de-duplicated by title."""
    seen, out = set(), []
    for x in items:
        if not x["title"] or not (re.search(x["match"], x["title"], re.I) if x.get("match") else CRYPTO_WORDS.search(x["title"])):
            continue
        if x.get("exclude") and re.search(x["exclude"], x["title"], re.I):
            continue
        key = _norm(x["title"])[:80]
        if key in seen:
            continue
        seen.add(key)
        out.append({k: v for k, v in x.items() if k not in ("match", "exclude")})
    return out


def _similar(a: str, b: str) -> bool:
    wa, wb = set(_norm(a).split()), set(_norm(b).split())
    return len(wa & wb) / max(1, min(len(wa), len(wb))) >= 0.5


OLD_SCALE = {0: 0, 1: 2, 2: 4, 3: 7}       # items scored before 8 Dec 2026 used 0-3 (display + daily desk)


def sev10(x: dict) -> int:
    v = int(x.get("severity") or 0)
    return v if x.get("scale") == 10 else OLD_SCALE.get(v, min(10, v))


def confirmed(x: dict, items: list[dict]) -> tuple[bool, list[str]]:
    others = sorted({y["source"] for y in items if y is not x and y["source"] != x["source"]
                     and _similar(x["title"], y["title"])})
    return x.get("tier") == 1 or bool(others), others


def effective(x: dict, items: list[dict]) -> int:
    """0-10 severity after the confirmation check: unconfirmed single-outlet headlines count 2 points less."""
    ok, _ = confirmed(x, items)
    return sev10(x) if ok else max(0, sev10(x) - 2)


def decide(scored: list[dict], now_ms: int) -> dict:
    """Daily desk (long-only): {"exit": {coin: why}, "block_until": {coin: ts}, "events": [...]}.
    Negative news: effective >= 4 blocks buys 24h; >= 7 exits now and blocks 48h."""
    out = {"exit": {}, "block_until": {}, "events": []}
    for x in scored:
        eff = effective(x, scored)
        if x["direction"] != "negative" or eff < 4:
            continue
        ok, others = confirmed(x, scored)
        out["events"].append({"title": x["title"], "source": x["source"], "severity": eff, "coins": x["coins"],
                              "confirmed": ok, "also_in": others})
        for c in x["coins"]:
            hours = 48 if eff >= 7 else 24
            out["block_until"][c] = max(out["block_until"].get(c, 0), now_ms + hours * HOUR_MS)
            if eff >= 7:
                out["exit"][c] = f"{x['source']}: {x['title']}"
    return out


def news_actions(items: list[dict], now_ms: int, coins: list[str]) -> dict:
    """Intraday desk, every account alike. items carry scored_ts.
    {"block": {coin: {"long"|"short"}}, "close": {coin: {...}}, "size_factor": 0.5|1.0, "events": [...]}"""
    out = {"block": {}, "close": {}, "size_factor": 1.0, "events": []}
    for x in items:
        if x.get("scale") != 10:          # old 0-3 scores are shown, never acted on by the intraday desk
            continue
        eff = effective(x, items)
        if x.get("direction") not in ("negative", "positive") or eff < 4:
            continue
        hours = 24 if eff >= 6 else 12
        if now_ms - x.get("scored_ts", now_ms) > hours * HOUR_MS:
            continue
        against = "long" if x["direction"] == "negative" else "short"
        listed = [str(c).upper() for c in x.get("coins") or []]
        targets = list(coins) if ("ALL" in listed or x.get("scope") == "market") else [c for c in listed if c in coins]
        for c in targets:
            out["block"].setdefault(c, set()).add(against)
            if eff >= 6:
                out["close"].setdefault(c, set()).add(against)
        if eff >= 6 and targets:
            out["size_factor"] = 0.5
        out["events"].append({"title": x["title"], "source": x["source"], "severity": eff, "against": against,
                              "coins": targets, "until": x.get("scored_ts", now_ms) + hours * HOUR_MS})
    return out


# ---------------------------------------------------------------------------- archive
ARCHIVE_SCHEMA = """CREATE TABLE IF NOT EXISTS headlines (
    key TEXT PRIMARY KEY, ts_pub INTEGER, ts_scored INTEGER, source TEXT, tier INTEGER, title TEXT, url TEXT,
    severity INTEGER, scope TEXT, surprise INTEGER, category TEXT, direction TEXT, coins TEXT, why TEXT);
CREATE TABLE IF NOT EXISTS reaction (key TEXT, coin TEXT, horizon_h INTEGER, price REAL,
    PRIMARY KEY (key, coin, horizon_h));"""
HORIZONS = (0, 1, 4, 24)


class NewsArchive:
    """Every screened headline, kept for good, plus the price of each affected coin (and BTC) at 0/1/4/24h."""

    def __init__(self, path):
        self.path, self._db = Path(path), None

    @property
    def db(self):
        if self._db is None:    # opened on first use, so desks that never screen news never create the file
            import sqlite3
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self._db = sqlite3.connect(self.path)
            self._db.executescript(ARCHIVE_SCHEMA)
        return self._db

    def add(self, scored: list[dict], now_ms: int):
        import json
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO headlines VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", [
                (_norm(x["title"])[:80], x.get("ts"), now_ms, x.get("source"), x.get("tier"), x.get("title"), x.get("url"),
                 sev10(x), x.get("scope"), x.get("surprise"), x.get("category"), x.get("direction"),
                 json.dumps(x.get("coins") or []), x.get("why")) for x in scored])

    def fill(self, prices: dict[str, float], now_ms: int, coins: tuple) -> int:
        """Called every 15 min with current mark prices: records each due horizon once."""
        import json
        rows = []
        for key, ts, cj in self.db.execute("SELECT key, ts_scored, coins FROM headlines WHERE ts_scored > ?",
                                           (now_ms - 25 * HOUR_MS,)).fetchall():
            listed = [c for c in json.loads(cj or "[]") if c in coins]
            for c in sorted(set(["BTC"] + (list(coins) if "ALL" in json.loads(cj or "[]") else listed))):
                if c not in prices:
                    continue
                for h in HORIZONS:
                    if now_ms >= ts + h * HOUR_MS:
                        rows.append((key, c, h, prices[c]))
        with self.db:
            self.db.executemany("INSERT OR IGNORE INTO reaction VALUES (?,?,?,?)", rows)
        return len(rows)


# ---------------------------------------------------------------------------- shared news hub
class NewsHub:
    """One scored-headline store shared by every desk (data/news_hub.json), so headlines are screened once.
    Keeps severity >= 2 (of 10) items for 24h; every screened headline also goes to the archive. Screening runs at most every `min_interval_min` minutes."""

    def __init__(self, path, feed: HeadlineFeed, min_interval_min: float = 30, archive: NewsArchive | None = None):
        self.path, self.feed, self.min_ms, self.archive = path, feed, int(min_interval_min * 60_000), archive

    def load(self) -> dict:
        import json
        try:
            return json.loads(self.path.read_text())
        except (OSError, ValueError):
            return {"updated": 0, "seen": [], "items": []}

    def update(self, screen, now_ms: int) -> list[dict]:
        """screen(items) -> scored items (the News Scout). Returns the current 24h list."""
        import json
        d = self.load()
        if now_ms - d.get("updated", 0) >= self.min_ms:
            items = self.feed.fetch(now_ms)
            seen = set(d["seen"])
            new = [x for x in items if _norm(x["title"])[:80] not in seen]
            scored = screen(new) if new else []
            if self.archive is not None and scored:
                try:
                    self.archive.add(scored, now_ms)
                except Exception as e:  # noqa: BLE001  the archive must never stop trading
                    log.warning("news archive failed: %s", e)
            d["seen"] = (d["seen"] + [_norm(x["title"])[:80] for x in new])[-800:]
            d["items"] = [x for x in d["items"] if now_ms - x["scored_ts"] < 24 * HOUR_MS] + \
                [{**x, "scored_ts": now_ms} for x in scored if sev10(x) >= 2]
            d["updated"] = now_ms
            self.path.parent.mkdir(parents=True, exist_ok=True)
            self.path.write_text(json.dumps(d))
        return [x for x in d["items"] if now_ms - x["scored_ts"] < 24 * HOUR_MS]


# ---------------------------------------------------------------------------- macro calendar
CALENDAR_URL = "https://nfs.faireconomy.media/ff_calendar_thisweek.json"   # free public feed (unofficial)


class MacroCalendar:
    """High-impact USD releases (CPI, FOMC, payrolls...) from a free weekly calendar feed, cached 6h.
    Feeds the risk layer's news blackout automatically. If the feed is down, the cached copy is used."""

    def __init__(self, path, url: str = CALENDAR_URL, countries=("USD",), impacts=("High",)):
        self.path, self.url, self.countries, self.impacts = path, url, set(countries), set(impacts)

    def events(self, now_ms: int) -> list[dict]:
        import json
        from datetime import datetime
        cached = {}
        try:
            cached = json.loads(self.path.read_text())
        except (OSError, ValueError):
            pass
        if now_ms - cached.get("fetched", 0) > 6 * HOUR_MS:
            try:
                r = requests.get(self.url, timeout=10, headers={"User-Agent": "crypto-desk-paper/0.1"})
                if r.ok:
                    cached = {"fetched": now_ms, "raw": r.json()}
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    self.path.write_text(json.dumps(cached))
            except (requests.RequestException, ValueError) as e:
                log.debug("calendar fetch failed: %s", type(e).__name__)
        out = []
        for e in cached.get("raw", []):
            if e.get("country") in self.countries and e.get("impact") in self.impacts:
                try:
                    ts = int(datetime.fromisoformat(e["date"]).timestamp() * 1000)
                except (KeyError, ValueError):
                    continue
                out.append({"name": f"{e['country']} {e['title']}", "ts": ts, "impact": e["impact"]})
        return sorted(out, key=lambda x: x["ts"])
