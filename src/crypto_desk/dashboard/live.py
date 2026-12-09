"""'What's happening now' for the dashboard: setup radar, close calls, scored news, plain-English summary.

Read-only. Uses the dashboard's candle cache and the bot's own indicator code (indicators.enrich), so the
trend, trigger levels and flush tests shown here are the same ones the scanner applies every 15 minutes.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

import numpy as np
import pandas as pd

from ..indicators import enrich
from ..levels import levels

TF_MS = {"15m": 900_000, "1h": 3_600_000, "4h": 14_400_000, "1d": 86_400_000}


def frame(rows: list, tf: str, now_ms: int) -> pd.DataFrame:
    """Closed candles only (the scanner never reads a forming bar), enriched like the live desk."""
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows, columns=["ts", "open", "high", "low", "close", "volume"]).drop_duplicates("ts")
    df = df[df.ts + TF_MS[tf] <= now_ms]
    df.index = pd.to_datetime(df.ts, unit="ms", utc=True)
    return enrich(df) if len(df) > 60 else df


def _f(x) -> float | None:
    try:
        v = float(x)
    except (TypeError, ValueError):
        return None
    return None if np.isnan(v) else v


def trend(h4: pd.DataFrame, d1: pd.DataFrame) -> tuple[int, str]:
    """Same rule as Scanner.htf_direction: 4h EMA20 vs EMA50 AND daily close vs its 200-day average."""
    if h4.empty or d1.empty or "ema20" not in h4 or "sma200" not in d1 or _f(d1["sma200"].iloc[-1]) is None:
        return 0, "not enough history"
    up4, dn4 = h4.ema20.iloc[-1] > h4.ema50.iloc[-1], h4.ema20.iloc[-1] < h4.ema50.iloc[-1]
    upd, dnd = d1.close.iloc[-1] > d1.sma200.iloc[-1], d1.close.iloc[-1] < d1.sma200.iloc[-1]
    if up4 and upd:
        return 1, "4h and daily both up"
    if dn4 and dnd:
        return -1, "4h and daily both down"
    return 0, ("4h up, daily down" if up4 and dnd else "4h down, daily up" if dn4 and upd else "flat")


def radar(get, coins: list[str], cfg: dict, now_ms: int, flush_coins: set[str]) -> list[dict]:
    p = (cfg.get("intraday") or {})
    fr, fv = float(p.get("flush_range_atr", 3.0)), float(p.get("flush_volume_ratio", 3.0))
    out = []
    for c in coins:
        try:
            h4, d1, m15 = frame(get(c, "4h"), "4h", now_ms), frame(get(c, "1d"), "1d", now_ms), frame(get(c, "15m"), "15m", now_ms)
            price = float(get(c, "15m")[-1][4])
        except Exception as e:  # noqa: BLE001
            out.append({"coin": c, "error": type(e).__name__})
            continue
        d, why = trend(h4, d1)
        h1 = frame(get(c, "1h"), "1h", now_ms)
        row = {"coin": c, "price": price, "trend": d, "trend_why": why, "levels": levels(h1, h4, m15, price)}
        if not h4.empty and "hh55" in h4:
            # the bar now forming compares its close with the 55 bars before it, i.e. the last 55 closed bars
            hh, ll = float(h4.high.iloc[-55:].max()), float(h4.low.iloc[-55:].min())
            nxt = int(h4.ts.iloc[-1]) + 2 * TF_MS["4h"]
            row["breakout"] = {"long_above": hh, "short_below": ll, "next_close": nxt,
                               "side": "long" if d == 1 else "short" if d == -1 else None}
            if d:
                lvl = hh if d == 1 else ll
                dist = (lvl / price - 1) * 100
                row["breakout"].update(level=lvl, dist_pct=dist,
                                       closeness=max(0.0, min(1.0, 1 - abs(dist) / 10)) if dist * d > 0 else 1.0)
        if c in flush_coins and not m15.empty and "range_atr" in m15:
            b = m15.iloc[-1]
            side = "short" if d == -1 else "long" if d == 1 else None
            cp_ok = (b.close_pos < 0.6 and b.body_atr > 0) if side == "short" else (b.close_pos > 0.4 and b.body_atr < 0) if side == "long" else False
            row["flush"] = {"side": side, "range_atr": _f(b.range_atr), "vol_ratio": _f(b.vol_ratio),
                            "close_pos": _f(b.close_pos), "need_range": fr, "need_vol": fv, "ts": int(b.ts),
                            "closeness": max(0.0, min(1.0, min((_f(b.range_atr) or 0) / fr, (_f(b.vol_ratio) or 0) / fv))),
                            "would_fire": bool(side and (b.range_atr or 0) > fr and (b.vol_ratio or 0) > fv and cp_ok)}
        out.append(row)
    return out


def close_calls(get, coins: list[str], cfg: dict, now_ms: int, flush_coins: set[str], days: int = 7) -> list[dict]:
    """Moments the bot looked at and did not trade: violent 15m candles that failed one flush test, and 4h
    closes that came within 1% of the breakout trigger. With what price did over the next 4 hours."""
    p = (cfg.get("intraday") or {})
    fr, fv = float(p.get("flush_range_atr", 3.0)), float(p.get("flush_volume_ratio", 3.0))
    since = now_ms - days * 86_400_000
    out = []
    for c in coins:
        try:
            h4, d1, m15 = frame(get(c, "4h"), "4h", now_ms), frame(get(c, "1d"), "1d", now_ms), frame(get(c, "15m"), "15m", now_ms)
        except Exception:  # noqa: BLE001
            continue
        if h4.empty or d1.empty or "ema20" not in h4:
            continue

        def trend_at(ts):
            a, b = h4[h4.ts + TF_MS["4h"] <= ts], d1[d1.ts + TF_MS["1d"] <= ts]
            return trend(a, b)[0] if len(a) > 50 and len(b) > 200 else 0

        def after(ts, px, side):
            f = m15[(m15.ts > ts) & (m15.ts <= ts + 4 * 3_600_000)]
            if f.empty:
                return None
            hi, lo = float(f.high.max()), float(f.low.min())
            fav = (px - lo) / px * 100 if side == "short" else (hi - px) / px * 100
            adv = (hi - px) / px * 100 if side == "short" else (px - lo) / px * 100
            return {"best_pct": round(fav, 2), "worst_pct": round(adv, 2), "complete": len(f) >= 16}

        if c in flush_coins and "range_atr" in m15:
            big = m15[(m15.ts >= since) & (m15.range_atr > fr * 0.8) & (m15.vol_ratio > fv * 0.8)]
            for _, b in big.iterrows():
                d = trend_at(int(b.ts) + TF_MS["15m"])
                side = "short" if b.body_atr > 0 else "long"
                fails = []
                if b.range_atr <= fr:
                    fails.append(f"size {b.range_atr:.1f}× normal (needs > {fr:g}×)")
                if b.vol_ratio <= fv:
                    fails.append(f"volume {b.vol_ratio:.1f}× (needs > {fv:g}×)")
                if side == "short" and b.close_pos >= 0.6:
                    fails.append(f"closed at {b.close_pos:.0%} of its range (needs < 60% for a short)")
                if side == "long" and b.close_pos <= 0.4:
                    fails.append(f"closed at {b.close_pos:.0%} of its range (needs > 40% for a long)")
                if (side == "short" and d != -1) or (side == "long" and d != 1):
                    fails.append(f"{side} is against the trend")
                if not fails:
                    continue        # it passed every test: a real setup, shown as a trade, not a close call
                out.append({"coin": c, "ts": int(b.ts), "setup": "id_flush", "side": side, "price": float(b.close),
                            "what": f"Violent 15m candle: {b.range_atr:.1f}× normal size on {b.vol_ratio:.1f}× volume",
                            "missed_by": fails, "after": after(int(b.ts) + TF_MS["15m"], float(b.close), side)})
        recent = h4[h4.ts >= since]
        for i in recent.index:
            k = h4.index.get_loc(i)
            if k < 55:
                continue
            b = h4.iloc[k]
            prior = h4.iloc[k - 55:k]
            hh, ll = float(prior.high.max()), float(prior.low.min())
            close_ts = int(b.ts) + TF_MS["4h"]
            d = trend_at(close_ts)
            for side, lvl in (("long", hh), ("short", ll)):
                gap = (lvl / b.close - 1) * 100
                if side == "long" and 0 < gap <= 1 or side == "short" and -1 <= gap < 0:
                    fails = [f"4h closed {abs(gap):.2f}% short of the {('high' if side == 'long' else 'low')} at {lvl:,.6g}"]
                    if (side == "long" and d != 1) or (side == "short" and d != -1):
                        fails.append(f"{side} is against the trend")
                    out.append({"coin": c, "ts": int(b.ts), "setup": "id_donchian4h", "side": side, "price": float(b.close),
                                "what": f"4h candle closed near its 55-bar {'high' if side == 'long' else 'low'}",
                                "missed_by": fails, "after": after(close_ts, float(b.close), side)})
    return sorted(out, key=lambda x: -x["ts"])[:40]


def news(data_dir: Path, coins: list[str], now_ms: int) -> dict:
    from ..ai.news import confirmed, effective, news_actions, sev10
    try:
        raw = json.loads((data_dir / "news_hub.json").read_text()).get("items", [])
    except (OSError, ValueError):
        raw = []
    items = []
    for x in raw:
        ok, others = confirmed(x, raw)
        items.append({k: x.get(k) for k in ("title", "source", "url", "ts", "scored_ts", "direction", "coins", "why",
                                             "scope", "category", "surprise", "tier")}
                     | {"severity": effective(x, raw), "raw_severity": sev10(x), "confirmed": ok, "also": others,
                        "new_scale": x.get("scale") == 10})
    items.sort(key=lambda x: -(x.get("ts") or x.get("scored_ts") or 0))
    act = news_actions(raw, now_ms, coins)
    return {"items": items[:60],
            "active": [{**e, "against": e["against"]} for e in act["events"]],
            "size_factor": act["size_factor"]}


def summary(rad: list[dict], accounts: list[dict], nw: dict) -> list[dict]:
    """The 'what's happening now' sentences, as segments the UI can style: {t, tone?}."""
    seg: list[dict] = []
    intr = [a for a in accounts if a.get("group") == "intraday"]
    pos = [p | {"account": a["id"]} for a in intr for p in (a.get("positions") or [])]
    if pos:
        coins = sorted({p.get("coin") or str(p.get("symbol", "")).split("/")[0] for p in pos})
        seg.append({"t": f"{len(pos)} open position{'s' if len(pos) > 1 else ''} ({', '.join(coins)}). "})
    else:
        seg.append({"t": "No open trades. "})
    ok = [r for r in rad if "error" not in r]
    down = [r["coin"] for r in ok if r["trend"] == -1]
    up = [r["coin"] for r in ok if r["trend"] == 1]
    flat = [r["coin"] for r in ok if r["trend"] == 0]
    if down:
        seg += [{"t": f"{_list(down)} {'is' if len(down) == 1 else 'are'} in a "}, {"t": "downtrend", "tone": "neg"},
                {"t": " (only shorts allowed). "}]
    if up:
        seg += [{"t": f"{_list(up)} {'is' if len(up) == 1 else 'are'} in an "}, {"t": "uptrend", "tone": "pos"},
                {"t": " (only longs allowed). "}]
    if flat:
        seg.append({"t": f"{_list(flat)}: no clear trend, so no trades. "})
    near = sorted([r for r in ok if r.get("breakout", {}).get("dist_pct") is not None],
                  key=lambda r: abs(r["breakout"]["dist_pct"]))
    if near:
        r = near[0]
        b = r["breakout"]
        seg += [{"t": f"Nearest trigger: {r['coin']} would "}, {"t": b["side"], "tone": "pos" if b["side"] == "long" else "neg"},
                {"t": f" if a 4-hour candle closes {'above' if b['side'] == 'long' else 'below'} "},
                {"t": f"{b['level']:,.6g}", "tone": "strong"}, {"t": f" ({abs(b['dist_pct']):.1f}% away). "}]
    act = nw.get("active") or []
    if act:
        e = max(act, key=lambda x: x["severity"])
        seg += [{"t": "News "}, {"t": f"{e['severity']}/10", "tone": "sev"}, {"t": f": {e['title'][:90]}. New "},
                {"t": f"{e['against']}s", "tone": "strong"}, {"t": f" blocked on {_list(e['coins'])}. "}]
    return seg


def _list(xs: list[str]) -> str:
    xs = list(xs)
    return xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1] if xs else ""


class Now:
    """/api/now, rebuilt at most every 30s (candles come from the in-memory cache, so it's cheap)."""

    def __init__(self, candles, coins: list[str], cfg: dict, data_dir: Path):
        self.candles, self.coins, self.cfg, self.dir = candles, coins, cfg, data_dir
        p = cfg.get("intraday") or {}
        only = (p.get("setup_symbols") or {}).get("id_flush")
        self.flush_coins = set(only) if only else set(coins)
        self.hit = (0.0, None)

    def get(self, data) -> dict:
        ts, out = self.hit
        if out is not None and time.time() - ts < 30:
            return out
        now_ms = int(time.time() * 1000)
        rad = radar(self.candles.get, self.coins, self.cfg, now_ms, self.flush_coins)
        nw = news(self.dir, self.coins, now_ms)
        ov = data.overview()
        out = {"ts": now_ms, "radar": rad, "news": nw, "summary": summary(rad, ov.get("accounts", []), nw),
               "close_calls": close_calls(self.candles.get, self.coins, self.cfg, now_ms, self.flush_coins)}
        self.hit = (time.time(), out)
        return out
