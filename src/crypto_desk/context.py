"""Market Brief: one structured context sheet per setup, built from free public data.

Every section is optional: a failed fetch is recorded under "unavailable" and never blocks the run.
The brief is stored with the decision (table `briefs`) so the dashboard and the learning loop can see exactly
what the agents saw.

Sources (all public, no keys): Hyperliquid (candles, funding history, L2 book, open interest),
Binance futures (open-interest history, global long/short account ratio, taker buy/sell volume),
Bybit/OKX (funding), a free economic-calendar feed (macro events).
"""
from __future__ import annotations

import json
import logging
import math
import time
from datetime import datetime, timezone

import pandas as pd

from .filters import features_of, session_of
from .indicators import enrich, support_resistance
from .pricefmt import sig

log = logging.getLogger(__name__)
HOUR = 3_600_000

# Backtest record of the intraday setups (Hyperliquid costs, limit entries, 1% risk, trend filter on).
# id_flush (BTC only) and id_donchian4h (BTC+ETH+SOL): setup lab, 2020-07 -> 2026-12,
# docs/backtests/2026-12-08-setup-lab-summary.md. id_failed_break: docs/backtests/2026-12-07-intraday-swing.md.
# id_donchian4h also on BNB + DOGE from 8 Dec (whole period +0.06R / +0.08R): docs/backtests/expansion-2026-12-08.
BACKTEST_RECORD = {
    "id_flush": {"trades": 320, "win_rate": 40.6, "avg_r_net": -0.03, "avg_r_gross": 0.06, "profit_factor": 0.94},
    "id_donchian4h": {"trades": 889, "win_rate": 40.6, "avg_r_net": 0.045, "avg_r_gross": 0.06, "profit_factor": 1.23},
    # range bounce: the purely mechanical version failed (docs/backtests/range-2026-12-09); live it is AI-filtered
    "id_range": {"trades": 218, "win_rate": 25.7, "avg_r_net": -0.225, "profit_factor": 0.67,
                 "note": "mechanical rule, out-of-sample 2024-2026; the live account relies on the AI to filter"},
    "id_failed_break": {"trades": 1055, "win_rate": 36.4, "avg_r_net": -0.04, "avg_r_gross": 0.01, "profit_factor": 0.85},
}
COST_RATE = 0.00015 + 0.00045 + 0.0003      # maker in + taker out + stop slippage, as a fraction of notional


def _r(x, n=4):
    return None if x is None or (isinstance(x, float) and math.isnan(x)) else round(float(x), n)


class ContextBuilder:
    def __init__(self, cfg_raw: dict | None = None, fetch: bool = True):
        self.cfg = cfg_raw or {}
        self.fetch = fetch
        self._ex: dict = {}
        self._cache: dict = {}

    # --- clients & cache ------------------------------------------------------------
    def _client(self, name: str):
        if name not in self._ex:
            import ccxt
            self._ex[name] = getattr(ccxt, name)({"enableRateLimit": True, "timeout": 10_000})
        return self._ex[name]

    def _get(self, key, fn, ttl=300):
        hit = self._cache.get(key)
        if hit and time.time() - hit[0] < ttl:
            return hit[1]
        v = fn()
        self._cache[key] = (time.time(), v)
        return v

    # --- sections -------------------------------------------------------------------------
    @staticmethod
    def structure(snap) -> dict:
        out = {}
        for tf in ("15m", "1h", "4h", "1d"):
            df = snap.candles.get(tf)
            if df is None or len(df) < 60:
                continue
            e = enrich(df.iloc[:-1]).iloc[-1]
            trend = "up" if e.ema20 > e.ema50 else "down"
            out[tf] = {"trend": trend, "close_vs_ema20_atr": _r((e.close - e.ema20) / e.atr, 2), "rsi": _r(e.rsi, 1),
                       "macd_hist": _r(e["hist"], 4), "atr_pct": _r(e.atr_pct * 100, 3),
                       "range_pos_20": _r((e.close - e.ll20) / (e.hh20 - e.ll20), 2) if e.hh20 > e.ll20 else None}
        return out

    @staticmethod
    def levels(snap, price: float, atr1h: float) -> dict:
        d1, h1, m15 = snap.candles.get("1d"), snap.candles.get("1h"), snap.candles.get("15m")
        lv = {}
        if d1 is not None and len(d1) > 2:
            y = d1.iloc[-2]
            lv["prev_day_high"], lv["prev_day_low"] = float(y.high), float(y.low)
        if h1 is not None and len(h1):
            wk = h1[h1.index >= h1.index[-1].normalize() - pd.Timedelta(days=h1.index[-1].weekday())]
            if len(wk):
                lv["week_open"] = float(wk.iloc[0].open)
        if m15 is not None and len(m15) > 40:
            e = enrich(m15.iloc[:-1]).iloc[-1]
            lv["vwap"] = sig(e.vwap)
            if "asia_hi" in e and pd.notna(e.asia_hi):
                lv["asia_high"], lv["asia_low"] = float(e.asia_hi), float(e.asia_lo)
        step = 10 ** max(0, int(math.log10(price)) - 1)          # BTC 1000, ETH 100, SOL 10
        lv["round_above"], lv["round_below"] = math.ceil(price / step) * step, math.floor(price / step) * step
        if h1 is not None and len(h1) > 60:
            sr = support_resistance(enrich(h1.iloc[:-1]).tail(300), window=5, tolerance=0.004)
            lv["support_1h"], lv["resistance_1h"] = sr["support"][:2], sr["resistance"][:2]
        dist = {k: _r((v - price) / atr1h, 2) for k, v in lv.items() if isinstance(v, (int, float)) and atr1h}
        return {"levels": lv, "distance_atr_1h": dist}

    def volatility(self, f: dict) -> dict:
        h1 = f.get("1h", {})
        return {"atr_pct_1h": _r(h1.get("atr_pct", 0) * 100, 3), "regime_vs_normal": _r(features_of(f).get("vol_regime"), 2),
                "atr_percentile_100": _r(h1.get("atr_rank100"), 2),
                "label": None if not h1.get("atr_pct_med") else
                ("quiet" if h1["atr_pct"] / h1["atr_pct_med"] < 0.7 else
                 "normal" if h1["atr_pct"] / h1["atr_pct_med"] < 1.5 else "elevated" if h1["atr_pct"] / h1["atr_pct_med"] < 3 else "extreme")}

    def positioning(self, coin: str, snap, unavailable: list) -> dict:
        out: dict = {}
        hl = snap.symbol
        try:
            fr = self._get(("hlfund", coin), lambda: self._client("hyperliquid").fetch_funding_rate_history(
                hl, since=int(time.time() * 1000) - 24 * HOUR))
            rates = [float(x["fundingRate"]) for x in fr]
            out["funding_hl_8h"] = _r((snap.funding_rate or 0) * 8, 6)
            out["funding_hl_24h_avg_8h"] = _r(sum(rates) / len(rates) * 8, 6) if rates else None
            out["funding_trend"] = None if len(rates) < 8 else ("rising" if sum(rates[-4:]) > sum(rates[:4]) else "falling")
        except Exception as e:  # noqa: BLE001
            unavailable.append(f"hyperliquid funding: {type(e).__name__}")
        for venue in ("binanceusdm", "bybit", "okx"):
            try:
                out[f"funding_{venue}_8h"] = _r(self._get(("fund", venue, coin), lambda v=venue: self._client(v)
                                                          .fetch_funding_rate(f"{coin}/USDT:USDT")["fundingRate"]), 6)
            except Exception as e:  # noqa: BLE001
                unavailable.append(f"{venue} funding: {type(e).__name__}")
        bsym = f"{coin}USDT"
        try:
            oi = self._get(("oi", coin), lambda: self._client("binanceusdm").fetch_open_interest_history(
                f"{coin}/USDT:USDT", "1h", limit=25))
            v = [float(x["openInterestAmount"]) for x in oi]
            out["oi_change_1h_pct"] = _r((v[-1] / v[-2] - 1) * 100, 2)
            out["oi_change_4h_pct"] = _r((v[-1] / v[-5] - 1) * 100, 2)
            out["oi_change_24h_pct"] = _r((v[-1] / v[0] - 1) * 100, 2)
        except Exception as e:  # noqa: BLE001
            unavailable.append(f"binance open interest: {type(e).__name__}")
        try:
            ls = self._get(("ls", coin), lambda: self._client("binanceusdm").fapiDataGetGlobalLongShortAccountRatio(
                {"symbol": bsym, "period": "1h", "limit": 2}))
            out["long_short_account_ratio"] = _r(float(ls[-1]["longShortRatio"]), 3)
            out["long_accounts_pct"] = _r(float(ls[-1]["longAccount"]) * 100, 1)
        except Exception as e:  # noqa: BLE001
            unavailable.append(f"binance long/short: {type(e).__name__}")
        try:
            tk = self._get(("taker", coin), lambda: self._client("binanceusdm").fapiDataGetTakerlongshortRatio(
                {"symbol": bsym, "period": "1h", "limit": 24}))
            buy = [float(x["buyVol"]) for x in tk]
            sell = [float(x["sellVol"]) for x in tk]
            out["taker_buy_sell_1h"] = _r(buy[-1] / sell[-1], 3) if sell[-1] else None
            out["taker_buy_sell_4h"] = _r(sum(buy[-4:]) / sum(sell[-4:]), 3) if sum(sell[-4:]) else None
            out["cvd_24h_base"] = _r(sum(buy) - sum(sell), 2)
        except Exception as e:  # noqa: BLE001
            unavailable.append(f"binance taker volume: {type(e).__name__}")
        try:
            ob = self._get(("ob", coin), lambda: self._client("hyperliquid").fetch_order_book(hl, limit=20), ttl=30)
            bid = sum(q for _, q in ob["bids"])
            ask = sum(q for _, q in ob["asks"])
            out["book_imbalance"] = _r((bid - ask) / (bid + ask), 3) if bid + ask else None
            out["book_depth_usd"] = _r((bid + ask) * snap.last, 0)
        except Exception as e:  # noqa: BLE001
            unavailable.append(f"hyperliquid book: {type(e).__name__}")
        return out

    @staticmethod
    def flush_proxy(snap, positioning: dict) -> dict:
        m15 = snap.candles.get("15m")
        if m15 is None or len(m15) < 40:
            return {}
        e = enrich(m15.iloc[:-1]).tail(8)
        big = e[(e.range_atr > 3) & (e.vol_ratio > 3)]
        oi = positioning.get("oi_change_1h_pct")
        return {"flush_bars_last_2h": int(len(big)),
                "likely_liquidations": bool(len(big)) and (oi is not None and oi < -1.0)}

    @staticmethod
    def cross_asset(coin: str, snaps: dict) -> dict:
        btc = next((s for k, s in snaps.items() if k.startswith("BTC")), None)
        own = next((s for k, s in snaps.items() if k.startswith(coin)), None)
        if btc is None:
            return {}
        c = btc.candles.get("1h")
        if c is None or len(c) < 50:
            return {}
        out = {"btc_change_1h_pct": _r((c.close.iloc[-1] / c.close.iloc[-2] - 1) * 100, 2),
               "btc_change_4h_pct": _r((c.close.iloc[-1] / c.close.iloc[-5] - 1) * 100, 2),
               "btc_change_24h_pct": _r((c.close.iloc[-1] / c.close.iloc[-25] - 1) * 100, 2)}
        if own is not None and coin != "BTC":
            o = own.candles["1h"]
            j = pd.concat([c.close.pct_change(), o.close.pct_change()], axis=1).dropna().tail(48)
            out["corr_to_btc_48h"] = _r(j.corr().iloc[0, 1], 2) if len(j) > 10 else None
        return out

    @staticmethod
    def account_state(acct, prices: dict, journal, name: str) -> dict:
        eq = acct.equity(prices)
        rows = journal.db.execute("SELECT net_pnl FROM trades WHERE account=? AND status='closed' ORDER BY closed_ts DESC "
                                  "LIMIT 10", (name,)).fetchall()
        streak = 0
        for (p,) in rows:
            if p is not None and p < 0:
                streak += 1
            else:
                break
        return {"equity": _r(eq, 2), "today_pct": _r((eq / acct.day_start_equity - 1) * 100, 2) if acct.day_start_equity else None,
                "from_peak_pct": _r((eq / acct.peak_equity - 1) * 100, 2) if acct.peak_equity else None,
                "open_positions": len(acct.positions), "resting_orders": len(acct.orders), "losing_streak": streak}

    # --- the brief ------------------------------------------------------------------
    def build(self, sd: dict, plan, snap, snaps: dict, acct=None, prices=None, journal=None, account: str = "",
              news: list | None = None, events: list | None = None, shadow_record: dict | None = None) -> dict:
        coin = sd["symbol"].split("/")[0]
        f = sd["features"]
        price = f["price"]
        atr1h = f.get("1h", {}).get("atr") or 0
        unavailable: list[str] = []
        b: dict = {"coin": coin, "setup": sd["playbook"], "direction": sd["direction"], "price": price,
                   "time_utc": datetime.fromtimestamp(sd["ts"] / 1000, timezone.utc).isoformat(timespec="minutes"),
                   "session": session_of(f.get("15m", {}).get("utc_hour", datetime.now(timezone.utc).hour)),
                   "why_flagged": sd.get("reasons", [])}
        b["structure"] = self.structure(snap)
        b.update(self.levels(snap, price, atr1h))
        try:
            b["support_resistance"] = sr_brief(snap.candles, price)
        except Exception:  # noqa: BLE001
            unavailable.append("support_resistance")
        b["volatility"] = self.volatility(f)
        b["positioning"] = self.positioning(coin, snap, unavailable) if self.fetch else {}
        b["liquidation_proxy"] = self.flush_proxy(snap, b["positioning"])
        b["cross_asset"] = self.cross_asset(coin, snaps)
        b["filter_features"] = {k: (_r(v, 3) if isinstance(v, float) else v) for k, v in features_of(f).items()}
        if plan is not None:
            dist = abs((plan.limit_price or plan.entry) - plan.stop)
            b["plan"] = {"entry": sig(plan.limit_price or plan.entry), "stop": sig(plan.stop), "first_target": sig(plan.tp1),
                         "stop_distance_pct": _r(dist / price * 100, 3), "stop_distance_atr_1h": _r(dist / atr1h, 2) if atr1h else None,
                         "cost_as_share_of_risk": _r(COST_RATE * price / dist, 3) if dist else None}
        b["macro_events_next_6h"] = [e for e in (events or []) if 0 <= (e["ts"] - sd["ts"]) <= 6 * HOUR][:5]
        from .ai.news import effective
        b["news_24h"] = [{"title": n["title"], "source": n["source"], "severity_0_10": effective(n, news),
                          "direction": n["direction"], "scope": n.get("scope")}
                         for n in (news or []) if coin in (n.get("coins") or [coin]) or "ALL" in (n.get("coins") or [])][:6]
        if acct is not None:
            b["account"] = self.account_state(acct, prices or {}, journal, account)
        b["setup_record"] = {"backtest_2020_2026": BACKTEST_RECORD.get(sd["playbook"]), "live_shadow_30d": shadow_record}
        b["unavailable"] = unavailable
        return b


def sr_brief(candles: dict, price: float) -> dict:
    """Support/resistance zones from code (levels.py): price, how many swing points turned there, strength 1-3,
    busy volume zone, distance in 1h ATRs (negative = below price), plus whether price is in a confirmed range."""
    from .levels import read
    lv = read(candles, price)

    def z(x):
        return {"price": _r(x["price"], 6), "touches": x["touches"], "strength": x["strength"],
                "volume_zone": x["volume_node"], "distance_atr_1h": x["dist_atr"]}
    rn = lv.get("range")
    return {"support": [z(x) for x in lv["support"]], "resistance": [z(x) for x in lv["resistance"]],
            "range_now": None if not rn else {"bottom": rn["bottom"], "top": rn["top"], "hours": rn["hours"],
                                              "touches_bottom": rn["touches_bottom"], "touches_top": rn["touches_top"],
                                              "width_atr_1h": rn["width_atr"], "adx_1h": rn["adx"],
                                              "confirmed": rn["valid"], "why_not": rn["why_not"]}}


BRIEF_SCHEMA = """CREATE TABLE IF NOT EXISTS briefs (id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER, symbol TEXT,
    playbook TEXT, direction TEXT, brief TEXT);"""


def store_brief(db, brief: dict, sd: dict) -> int:
    db.executescript(BRIEF_SCHEMA)
    cur = db.execute("INSERT INTO briefs (ts, symbol, playbook, direction, brief) VALUES (?,?,?,?,?)",
                     (sd["ts"], sd["symbol"], sd["playbook"], sd["direction"], json.dumps(brief, default=str)))
    db.commit()
    return cur.lastrowid
