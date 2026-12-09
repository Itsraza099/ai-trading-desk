"""Scanner. Pure code, flags candidate setups.

The playbooks read ONLY a feature dict (last closed candle per timeframe + market extras), so the
live desk and the backtester run exactly the same rules.

Playbooks:
  trend_follow   1h/4h trend up (down), 15m pullback to EMA20 holds
  trend_htf      4h trend, 1h pullback to EMA20 holds (slower, bigger target)
  mean_reversion 15m RSI extreme and stretched from VWAP
  news_reaction  5m volume spike with a big candle
  squeeze_watch  crowded funding (cross-exchange) with rising open interest
  vol_breakout   1h breaks its 20-bar range after a quiet (compressed) spell
  flush_fade     15m liquidation-style flush that closes off its extreme
  stand_aside    suppresses all of the above for that symbol
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

import pandas as pd

from .feed import Snapshot
from .indicators import FEATURE_COLS, enrich, support_resistance

PLAYBOOKS = ("trend_follow", "trend_htf", "mean_reversion", "news_reaction", "squeeze_watch", "vol_breakout",
             "flush_fade", "id_pullback", "id_asia_break", "id_failed_break", "id_flush", "id_donchian4h", "stand_aside")
# Intraday swing setups (pre-registered 7 Dec 2026). All take the higher-timeframe direction as a filter:
# long only if the 4h EMA20 > EMA50 and the daily close > its 200-day SMA; short only in the mirror case.
INTRADAY = ("id_pullback", "id_asia_break", "id_failed_break", "id_flush", "id_donchian4h")
# Setups that read a 4h bar fire only in the first 15 minutes after that bar closes (once per bar),
# exactly as tested in docs/backtests/2026-12-08-setup-lab-summary.md.
ONCE_PER_4H = {"id_donchian4h"}
H4_MS, M15_MS = 4 * 3_600_000, 15 * 60_000
PLAYBOOK_TFS = {"trend_follow": ("15m",), "mean_reversion": ("15m",), "news_reaction": ("5m", "15m"),
                "flush_fade": ("15m",), "id_pullback": ("15m",), "id_asia_break": ("15m",), "id_flush": ("15m",)}
# (intraday setups also read "1d"; without it htf_direction() is 0 and they simply don't fire)
DAILY_FILTERED = {"trend_follow", "trend_htf", "vol_breakout"}   # only trade with the daily trend
CROWDING_SENSITIVE = {"trend_follow", "trend_htf", "vol_breakout", "news_reaction"}


@dataclass
class Setup:
    symbol: str
    playbook: str
    direction: str | None          # "long" | "short" | None (watch only)
    score: float                   # 0..1
    reasons: list[str]
    features: dict = field(default_factory=dict)
    ts: int = 0
    risk_scale: float = 1.0        # set by code from volatility, never by agents

    def to_dict(self) -> dict:
        return asdict(self)


def row_features(row: pd.Series) -> dict:
    return {k: round(float(row[k]), 6) for k in FEATURE_COLS if k in row and pd.notna(row[k])}


def compute_features(snap: Snapshot, extra: dict | None = None) -> tuple[dict, dict[str, pd.DataFrame]]:
    """Live: enrich closed candles (drop the forming one) and take the last row per timeframe."""
    frames = {tf: enrich(df.iloc[:-1] if len(df) > 1 else df) for tf, df in snap.candles.items()}
    f: dict = {"price": snap.last, "bid": snap.bid, "ask": snap.ask, "spread_bps": round(snap.spread_bps, 2),
               "funding_rate": snap.funding_rate, "open_interest": snap.open_interest, **(extra or {})}
    for tf, df in frames.items():
        if len(df) >= 30:
            f[tf] = row_features(df.iloc[-1])
    if "1h" in frames and len(frames["1h"]) > 30:
        f["levels_1h"] = {k: [round(x, 2) for x in v] for k, v in support_resistance(frames["1h"].tail(400)).items()}
    return f, frames


class Scanner:
    def __init__(self, params: dict):
        self.p = params
        self.enabled = set(params.get("playbooks") or PLAYBOOKS)

    def scan(self, snap: Snapshot, extra: dict | None = None, blackout: str | None = None,
             news_hot: bool = False) -> list[Setup]:
        f, _ = compute_features(snap, extra)
        one = snap.candles.get("1m")
        stale = one is not None and len(one) and snap.ts - int(one["ts"].iloc[-1]) > 3 * 60_000
        return self.scan_features(f, snap.symbol, snap.ts, blackout, news_hot, bool(stale))

    def scan_features(self, f: dict, symbol: str, ts: int, blackout: str | None = None, news_hot: bool = False,
                      stale: bool = False) -> list[Setup]:
        aside, scale = self._stand_aside(f, blackout, stale)
        if aside:
            return [Setup(symbol, "stand_aside", None, 1.0, aside, f, ts, 0.0)]
        out = []
        for name in PLAYBOOKS[:-1]:
            if name not in self.enabled:
                continue
            if name in ONCE_PER_4H and ts and (ts // M15_MS * M15_MS) % H4_MS != 0:
                continue
            r = getattr(self, "_" + name)(f, news_hot)
            if not r:
                continue
            d, sc, reasons = r
            if self.p.get("daily_filter") and name in DAILY_FILTERED and not self._with_daily_trend(f, d):
                continue
            crowd = self._crowded(f, d)
            if crowd and name in CROWDING_SENSITIVE:
                continue  # don't chase into a crowded side
            out.append(Setup(symbol, name, d, round(min(sc, 1.0), 2), reasons + ([crowd] if crowd else []), f, ts,
                             scale))
        return out

    # --- filters -----------------------------------------------------------
    def vol_regime(self, f: dict) -> float | None:
        h1 = f.get("1h", {})
        if h1.get("atr_pct") and h1.get("atr_pct_med"):
            return h1["atr_pct"] / h1["atr_pct_med"]
        return None

    def _stand_aside(self, f: dict, blackout, stale) -> tuple[list[str], float]:
        why, scale = [], 1.0
        if blackout:
            why.append(f"news blackout: {blackout}")
        if f.get("spread_bps", 0) > self.p["max_spread_bps"]:
            why.append(f"spread {f['spread_bps']:.1f}bps > {self.p['max_spread_bps']}")
        if stale:
            why.append("stale 1m data")
        need = {"1h", "4h"} | {tf for pb in self.enabled for tf in PLAYBOOK_TFS.get(pb, ())}
        for tf in sorted(need):
            if tf not in f:
                why.append(f"not enough {tf} history")
        h1 = f.get("1h")
        if h1:
            if self.p.get("vol_mode", "fixed") == "fixed":
                if h1["atr_pct"] > self.p["chaos_atr_pct"]:
                    why.append(f"1h ATR {h1['atr_pct']:.1%} of price: too chaotic")
            else:  # scaled: compare to this market's own recent normal
                vr = self.vol_regime(f)
                if vr is not None:
                    if vr > self.p.get("vol_block_ratio", 3.0):
                        why.append(f"1h volatility {vr:.1f}x its recent normal: too chaotic")
                    elif vr > 1:
                        scale = max(self.p.get("vol_min_scale", 0.25), 1 / vr)
        return why, round(scale, 3)

    @staticmethod
    def _with_daily_trend(f: dict, d: str | None) -> bool:
        """Longs only when the daily close is above its 200-day SMA, shorts only when below.
        No daily history -> no trade."""
        d1 = f.get("1d") or {}
        if "sma200" not in d1 or d is None:
            return False
        return d1["close"] > d1["sma200"] if d == "long" else d1["close"] < d1["sma200"]

    def _crowded(self, f: dict, d: str | None) -> str | None:
        fund = f.get("xfunding", f.get("funding_8h", f.get("funding_rate")))
        lim = self.p.get("crowding_funding", self.p["funding_extreme"])
        if fund is None or d is None:
            return None
        if d == "long" and fund > lim:
            return f"crowded longs (funding {fund:.4%})"
        if d == "short" and fund < -lim:
            return f"crowded shorts (funding {fund:.4%})"
        return None

    # --- playbooks -----------------------------------------------------------
    def _trend_follow(self, f, news_hot):
        m15, h1, h4 = f["15m"], f["1h"], f["4h"]
        if h4["close"] > h4["ema50"] and h1["ema20"] > h1["ema50"] > h1["ema200"]:
            if m15.get("touch_lo3") and m15["close"] > m15["ema20"] and 40 <= m15["rsi"] <= 65:
                sc = 0.6 + 0.2 * (m15["hist"] > 0) + 0.2 * (h1["close"] > h1["vwap"])
                return "long", sc, ["4h above EMA50", "1h EMAs stacked up", "15m pullback to EMA20 held",
                                    f"15m RSI {m15['rsi']:.0f}"]
        if h4["close"] < h4["ema50"] and h1["ema20"] < h1["ema50"] < h1["ema200"]:
            if m15.get("touch_hi3") and m15["close"] < m15["ema20"] and 35 <= m15["rsi"] <= 60:
                sc = 0.6 + 0.2 * (m15["hist"] < 0) + 0.2 * (h1["close"] < h1["vwap"])
                return "short", sc, ["4h below EMA50", "1h EMAs stacked down", "15m pullback to EMA20 rejected",
                                     f"15m RSI {m15['rsi']:.0f}"]
        return None

    def _trend_htf(self, f, news_hot):
        h1, h4 = f["1h"], f["4h"]
        if h4["ema20"] > h4["ema50"] and h4["close"] > h4["ema20"]:
            if h1.get("touch_lo3") and h1["close"] > h1["ema20"] and 40 <= h1["rsi"] <= 65:
                return "long", 0.7 + 0.1 * (h4["hist"] > 0) + 0.1 * (h4["close"] > h4["ema200"]), [
                    "4h EMA20 > EMA50", "1h pullback to EMA20 held", f"1h RSI {h1['rsi']:.0f}"]
        if h4["ema20"] < h4["ema50"] and h4["close"] < h4["ema20"]:
            if h1.get("touch_hi3") and h1["close"] < h1["ema20"] and 35 <= h1["rsi"] <= 60:
                return "short", 0.7 + 0.1 * (h4["hist"] < 0) + 0.1 * (h4["close"] < h4["ema200"]), [
                    "4h EMA20 < EMA50", "1h pullback to EMA20 rejected", f"1h RSI {h1['rsi']:.0f}"]
        return None

    def _mean_reversion(self, f, news_hot):
        m15 = f["15m"]
        stretch = (m15["close"] - m15["vwap"]) / m15["atr"] if m15.get("atr") and "vwap" in m15 else 0
        lv = f.get("levels_1h", {})
        k = self.p["vwap_stretch_atr"]
        if m15["rsi"] < self.p["rsi_oversold"] and stretch < -k:
            near = any(abs(m15["close"] - s) < f["1h"]["atr"] * 0.5 for s in lv.get("support", []))
            return "long", 0.6 + 0.3 * near, [f"15m RSI {m15['rsi']:.0f} oversold",
                                               f"{stretch:.1f} ATR below VWAP"] + (["at 1h support"] if near else [])
        if m15["rsi"] > self.p["rsi_overbought"] and stretch > k:
            near = any(abs(m15["close"] - r) < f["1h"]["atr"] * 0.5 for r in lv.get("resistance", []))
            return "short", 0.6 + 0.3 * near, [f"15m RSI {m15['rsi']:.0f} overbought",
                                                f"{stretch:.1f} ATR above VWAP"] + (["at 1h resistance"] if near else [])
        return None

    def _news_reaction(self, f, news_hot):
        c = f["5m"]
        if c.get("vol_ratio", 0) > self.p["volume_spike_ratio"] and abs(c.get("body_atr", 0)) > 1.5:
            d = "long" if c["body_atr"] > 0 else "short"
            return d, 0.5 + 0.4 * news_hot, [f"5m volume {c['vol_ratio']:.1f}x average",
                                              f"5m candle {abs(c['body_atr']):.1f} ATR"] + (
                                                 ["fresh news item"] if news_hot else [])
        return None

    def _squeeze_watch(self, f, news_hot):
        fund = f.get("xfunding", f.get("funding_8h", f.get("funding_rate")))
        oi = f.get("xoi_change_1h", f.get("oi_change_1h"))
        ext = self.p["funding_extreme"]
        if fund is not None and oi is not None and oi > 0.02:
            if fund > ext:
                return "short", 0.6, [f"funding {fund:.4%}: crowded longs", f"OI +{oi:.1%} in 1h"]
            if fund < -ext:
                return "long", 0.6, [f"funding {fund:.4%}: crowded shorts", f"OI +{oi:.1%} in 1h"]
        return None

    def _vol_breakout(self, f, news_hot):
        h1 = f["1h"]
        if not h1.get("compressed") or "hh20" not in h1:
            return None
        if h1["close"] > h1["hh20"] and h1.get("vol_ratio", 0) > 1.2:
            return "long", 0.7, ["1h volatility was compressed", "1h closed above its 20-bar high",
                                 f"volume {h1['vol_ratio']:.1f}x"]
        if h1["close"] < h1["ll20"] and h1.get("vol_ratio", 0) > 1.2:
            return "short", 0.7, ["1h volatility was compressed", "1h closed below its 20-bar low",
                                  f"volume {h1['vol_ratio']:.1f}x"]
        return None

    # --- intraday swing setups ----------------------------------------------------
    @staticmethod
    def htf_direction(f) -> int:
        h4, d1 = f.get("4h", {}), f.get("1d", {})
        if not h4 or "sma200" not in d1:
            return 0
        if h4["ema20"] > h4["ema50"] and d1["close"] > d1["sma200"]:
            return 1
        if h4["ema20"] < h4["ema50"] and d1["close"] < d1["sma200"]:
            return -1
        return 0

    def _id_pullback(self, f, news_hot):
        """15m pullback to EMA20 or VWAP in the higher-timeframe direction, then a close back on the trend side."""
        d, m = self.htf_direction(f), f["15m"]
        if d == 1 and (m.get("touch_lo3") or m.get("touch_vwap_lo3")) and m["close"] > m["ema20"] \
                and m["close"] > m["prev_close"] and 40 <= m["rsi"] <= 65:
            return "long", 0.7, ["4h + daily uptrend", "15m pulled back to EMA20/VWAP and turned up", f"RSI {m['rsi']:.0f}"]
        if d == -1 and (m.get("touch_hi3") or m.get("touch_vwap_hi3")) and m["close"] < m["ema20"] \
                and m["close"] < m["prev_close"] and 35 <= m["rsi"] <= 60:
            return "short", 0.7, ["4h + daily downtrend", "15m bounced to EMA20/VWAP and turned down", f"RSI {m['rsi']:.0f}"]
        return None

    def _id_asia_break(self, f, news_hot):
        """08:00-20:00 UTC: 15m close breaks the 00:00-08:00 UTC range on volume, in the higher-timeframe direction."""
        d, m = self.htf_direction(f), f["15m"]
        if "asia_hi" not in m or not 8 <= m.get("utc_hour", -1) < 20 or m.get("vol_ratio", 0) < 1.5:
            return None
        if d == 1 and m["close"] > m["asia_hi"] >= m["prev_close"]:
            return "long", 0.7, ["Asia range high broken on volume", f"volume {m['vol_ratio']:.1f}x", "4h + daily uptrend"]
        if d == -1 and m["close"] < m["asia_lo"] <= m["prev_close"]:
            return "short", 0.7, ["Asia range low broken on volume", f"volume {m['vol_ratio']:.1f}x", "4h + daily downtrend"]
        return None

    def _id_failed_break(self, f, news_hot):
        """1h sweep of the 20-bar low (high) that closes back inside, strong close, with the higher-timeframe trend."""
        d, h = self.htf_direction(f), f["1h"]
        if "ll20" not in h or h.get("vol_ratio", 0) < 1.2:
            return None
        if d == 1 and h["low"] < h["ll20"] < h["close"] and h["close_pos"] > 0.6:
            return "long", 0.7, ["1h swept the 20-bar low and closed back above it", "stop-hunt in an uptrend"]
        if d == -1 and h["high"] > h["hh20"] > h["close"] and h["close_pos"] < 0.4:
            return "short", 0.7, ["1h swept the 20-bar high and closed back below it", "stop-hunt in a downtrend"]
        return None

    def _id_donchian4h(self, f, news_hot):
        """4h close beyond the highest high (lowest low) of the previous 55 4h bars, with the trend filter.
        Added 8 Dec 2026 (the owner) after the setup lab: the only setup positive on BTC, ETH and SOL in both the
        2020-23 and 2024-26 samples (small edge, not statistically proven)."""
        d, q = self.htf_direction(f), f["4h"]
        if "hh55" not in q:
            return None
        if d == 1 and q["close"] > q["hh55"]:
            return "long", 0.7, ["4h closed above its 55-bar high", "4h + daily uptrend"]
        if d == -1 and q["close"] < q["ll55"]:
            return "short", 0.7, ["4h closed below its 55-bar low", "4h + daily downtrend"]
        return None

    def _id_flush(self, f, news_hot):
        """15m liquidation-style flush against the higher-timeframe trend that closes well off its extreme."""
        r = self._flush_fade(f, news_hot)
        d = self.htf_direction(f)
        if r and ((r[0] == "long" and d == 1) or (r[0] == "short" and d == -1)):
            return r[0], r[1], r[2] + ["with the 4h + daily trend"]
        return None

    def _flush_fade(self, f, news_hot):
        m = f["15m"]
        big = m.get("range_atr", 0) > self.p.get("flush_range_atr", 3.0) and m.get("vol_ratio", 0) > self.p.get(
            "flush_volume_ratio", 3.0)
        if not big:
            return None
        oi_drop = f.get("xoi_change_1h")
        conf = oi_drop is not None and oi_drop < -0.02
        extra = [f"OI {oi_drop:+.1%} in 1h (positions flushed)"] if conf else []
        if m["body_atr"] < 0 and m["close_pos"] > 0.4:
            return "long", 0.6 + 0.2 * conf, [f"15m flush down {m['range_atr']:.1f} ATR on {m['vol_ratio']:.1f}x volume",
                                              "closed well off the low"] + extra
        if m["body_atr"] > 0 and m["close_pos"] < 0.6:
            return "short", 0.6 + 0.2 * conf, [f"15m squeeze up {m['range_atr']:.1f} ATR on {m['vol_ratio']:.1f}x volume",
                                               "closed well off the high"] + extra
        return None
