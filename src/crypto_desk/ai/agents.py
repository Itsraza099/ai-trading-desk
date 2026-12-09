"""The AI desk for the ai_sma200 account. Agents can only REDUCE risk or say no:
- Chart Analyst (Sonnet): reads multi-timeframe chart images + computed indicators. On a buy signal it can
  approve, veto, or approve with a tighter stop; on open positions (daily) it can hold, tighten the stop or exit.
- Risk Challenger (Sonnet): argues against the buy; a "serious" objection blocks it.
- Post-Trade Reviewer (Sonnet): explains each closed trade and proposes a lesson (needs the owner's approval).
- News Scout (Haiku): headlines and top stories only; can block buys or exit on major confirmed events.
Sizing, the rule itself, max leverage and the kill switch stay in plain code.
"""
from __future__ import annotations

import json
import re
from dataclasses import dataclass

import pandas as pd

from ..indicators import atr, ema, macd, rsi, support_resistance
from ..pricefmt import px
from .client import AIClient

# ---------------------------------------------------------------------------- chart features
def chart_features(daily: pd.DataFrame, h4: pd.DataFrame | None = None) -> dict:
    """Numbers a chart reader looks at, from CLOSED daily candles (+ optional 4h)."""
    c = daily["close"]
    f: dict = {"close": float(c.iloc[-1])}
    for n in (50, 200):
        ma = c.rolling(n).mean().iloc[-1]
        f[f"sma{n}"] = round(float(ma), 2)
        f[f"pct_vs_sma{n}"] = round(float(c.iloc[-1] / ma - 1) * 100, 1)
    r = rsi(c)
    f["rsi14"] = round(float(r.iloc[-1]), 1)
    m = macd(c)
    f["macd_hist"] = round(float(m["hist"].iloc[-1]), 4)
    f["macd_hist_rising"] = bool(m["hist"].iloc[-1] > m["hist"].iloc[-2])
    a = atr(daily, 20)
    f["atr20"] = round(float(a.iloc[-1]), 4)
    f["atr_pct"] = round(float(a.iloc[-1] / c.iloc[-1] * 100), 2)
    v = daily["volume"]
    f["volume_5d_vs_30d"] = round(float(v.tail(5).mean() / v.tail(30).mean()), 2) if v.tail(30).mean() else None
    hi, lo = daily["high"], daily["low"]
    last20, prev20 = slice(-20, None), slice(-40, -20)
    hh, hl = hi.iloc[last20].max() > hi.iloc[prev20].max(), lo.iloc[last20].min() > lo.iloc[prev20].min()
    lh, ll = hi.iloc[last20].max() < hi.iloc[prev20].max(), lo.iloc[last20].min() < lo.iloc[prev20].min()
    f["structure"] = "uptrend (higher highs and lows)" if hh and hl else \
        "downtrend (lower highs and lows)" if lh and ll else "range / mixed"
    at_high = c.iloc[-1] >= c.tail(20).max() * 0.98
    at_low = c.iloc[-1] <= c.tail(20).min() * 1.02
    f["bearish_divergence"] = bool(at_high and r.iloc[-1] < r.iloc[-40:-5].max() - 5)
    f["bullish_divergence"] = bool(at_low and r.iloc[-1] > r.iloc[-40:-5].min() + 5)
    lv = support_resistance(daily.tail(200), window=5, tolerance=0.01)
    f["support"] = [round(x, 2) for x in lv["support"][:3]]
    f["resistance"] = [round(x, 2) for x in lv["resistance"][:3]]
    if h4 is not None and len(h4) > 60:
        c4 = h4["close"]
        f["h4_ema20_above_ema50"] = bool(ema(c4, 20).iloc[-1] > ema(c4, 50).iloc[-1])
        f["h4_rsi14"] = round(float(rsi(c4).iloc[-1]), 1)
    return f


# ---------------------------------------------------------------------------- schemas
def _obj(props: dict, req: list[str]) -> dict:
    return {"type": "object", "properties": props, "required": req, "additionalProperties": False}


CHART_READ = _obj({"trend": {"type": "string"}, "support_resistance": {"type": "string"},
                   "momentum": {"type": "string"}, "volume": {"type": "string"}, "divergence": {"type": "string"}},
                  ["trend", "support_resistance", "momentum", "volume", "divergence"])
ENTRY_SCHEMA = _obj({"decision": {"type": "string", "enum": ["approve", "veto", "tighten_stop"]},
                     "suggested_stop": {"type": ["number", "null"]}, "confidence": {"type": "number"},
                     "chart_read": CHART_READ, "reasons": {"type": "string"}},
                    ["decision", "suggested_stop", "confidence", "chart_read", "reasons"])
INTRADAY_ENTRY_SCHEMA = _obj({"decision": {"type": "string", "enum": ["approve", "veto", "tighten_stop"]},
                             "suggested_stop": {"type": ["number", "null"]},
                             "size_factor": {"type": "number", "description": "0.25-1.0; 1 = full planned size"},
                             "confidence": {"type": "number"}, "key_variables": {"type": "array", "items": {"type": "string"}},
                             "chart_read": CHART_READ, "reasons": {"type": "string"}},
                            ["decision", "suggested_stop", "size_factor", "confidence", "key_variables", "chart_read", "reasons"])
MANAGER_SCHEMA = _obj({"action": {"type": "string", "enum": ["hold", "tighten_stop", "exit"]},
                       "new_stop": {"type": ["number", "null"]}, "escalate": {"type": "boolean"},
                       "reasons": {"type": "string"}}, ["action", "new_stop", "escalate", "reasons"])
STRATEGIST_SCHEMA = _obj({"summary": {"type": "string"}, "proposals": {"type": "array", "items": _obj({
    "title": {"type": "string"}, "rationale": {"type": "string"},
    "setups": {"type": "array", "items": {"type": "string"}},
    "side": {"type": "string", "enum": ["long", "short", "both"]},
    "conditions": {"type": "array", "items": _obj({"field": {"type": "string"}, "op": {"type": "string"},
                                                   "value": {"anyOf": [{"type": "number"}, {"type": "string"},
                                                             {"type": "array", "items": {"type": "string"}}]}},
                                                  ["field", "op", "value"])}},
    ["title", "rationale", "setups", "side", "conditions"])}}, ["summary", "proposals"])
POSITION_SCHEMA = _obj({"action": {"type": "string", "enum": ["hold", "tighten_stop", "exit"]},
                        "new_stop": {"type": ["number", "null"]}, "chart_read": CHART_READ,
                        "reasons": {"type": "string"}}, ["action", "new_stop", "chart_read", "reasons"])
CHALLENGE_SCHEMA = _obj({"severity": {"type": "string", "enum": ["none", "minor", "serious"]},
                         "objections": {"type": "array", "items": {"type": "string"}}}, ["severity", "objections"])
REVIEW_SCHEMA = _obj({"cause": {"type": "string", "enum": [
    "thesis_played_out", "trend_failed", "entry_too_extended", "stop_too_tight", "news_shock", "noise", "other"]},
    "what_happened": {"type": "string"}, "lesson": {"type": ["string", "null"]},
    "rule_change": {"type": ["string", "null"]}}, ["cause", "what_happened", "lesson", "rule_change"])
DECISION_REVIEW_SCHEMA = _obj({"why_wrong": {"type": "string"},
    "misleading_variables": {"type": "array", "items": {"type": "string"}},
    "kind": {"type": "string", "enum": ["repeatable_error", "bad_luck", "unclear"]},
    "lesson": {"type": ["string", "null"]}}, ["why_wrong", "misleading_variables", "kind", "lesson"])
NEWS_CATEGORIES = ["security_break", "hack_exploit", "exchange_failure", "regulation_enforcement", "ban", "macro",
                   "flows", "adoption", "project_update", "opinion", "other"]
NEWS_SCHEMA = _obj({"items": {"type": "array", "items": _obj({
    "index": {"type": "integer"}, "severity": {"type": "integer"},
    "scope": {"type": "string", "enum": ["coin", "sector", "market"]},
    "surprise": {"type": "integer"}, "category": {"type": "string", "enum": NEWS_CATEGORIES},
    "direction": {"type": "string", "enum": ["negative", "positive", "neutral"]},
    "coins": {"type": "array", "items": {"type": "string"}}, "why": {"type": "string"}},
    ["index", "severity", "scope", "surprise", "category", "direction", "coins", "why"])}}, ["items"])

# ---------------------------------------------------------------------------- prompts (static -> cached)
ANALYST_SYSTEM = """You are the chart analyst on a small paper-trading desk for BTC and ETH perpetuals.
The desk follows a slow trend rule: be long while the daily close is above the 200-day average, otherwise cash.
You read charts like an experienced discretionary trader: trend structure (higher highs/lows), support and
resistance, momentum (RSI, MACD), volume, and divergences, across the daily and 4h charts you are shown.

You can only reduce risk. You cannot change position size, leverage or the rule, and you cannot open trades.
- For a BUY signal: "approve", "veto" (the chart shows a clear trap: e.g. buying straight into heavy
  resistance, a blow-off move, bearish divergence on a stretched move), or "tighten_stop" (approve, but the
  stop should sit under a nearby support level; give suggested_stop, which must be ABOVE the rule's stop).
- For an OPEN POSITION: "hold", "tighten_stop" (give new_stop, above the current stop, below the price), or
  "exit" (only for a clear breakdown).
Most signals deserve approval: the rule is the edge and the backtest shows it works. Veto only with a concrete
chart reason, and say it in plain English. Learn from the approved lessons and your scored track record below.
News is one input and is usually empty; do not invent news. Answer only in the requested JSON."""

CHALLENGER_SYSTEM = """You are the risk challenger on a small paper-trading desk. The analyst wants to buy BTC or
ETH because the daily close moved above its 200-day average. Your job is to argue against the trade: find the
strongest concrete reasons it could fail (resistance overhead, weak volume, divergence, a failed breakout
history, stretched momentum, hostile news). Rate them: "serious" only if you would bet against the trade,
"minor" for real but manageable concerns, "none" if the setup is clean. Be specific and brief. JSON only."""

REVIEWER_SYSTEM = """You review closed paper trades for a small BTC/ETH trend-following desk (rule: long above
the 200-day average, 3x ATR trailing stop, optional AI vetoes). For each trade say what happened, classify the
main cause, and if there is a genuine, reusable lesson, write it as one short sentence a chart analyst could
apply next time. Propose a rule change only when the evidence is strong; it will be shown to the owner and
never applied automatically. A single trade is weak evidence: say so rather than over-fitting. JSON only."""

DECISION_REVIEW_SYSTEM = """You review a call the AI on a paper day-trading desk got clearly wrong, once the outcome is known.
The desk trades BTC/ETH/SOL/BNB/DOGE perps on mechanical setups; an AI chart analyst approves or vetoes each one, a
challenger can block approved ones, and a news scout can block trades against strong news. You get the call, the
reasoning given at the time, the market brief it saw, and what the trade would have done (replayed on real prices,
net of fees). Explain in two or three sentences why the call was wrong, name the brief variables that misled it
(or that it underweighted), and say whether this looks like a repeatable error or just bad luck: a good call can
still lose. Propose at most one lesson, as one short sentence a chart analyst could apply next time, and only if
it is genuinely reusable; it is shown to the owner and used only if he approves it. JSON only."""

NEWS_SYSTEM = """You score crypto-market HEADLINES for a paper day-trading desk on BTC, ETH, SOL, BNB and DOGE perpetuals.
severity (0-10) = how strongly the news should move these coins over the next hours. Build it from:
- scope: "coin" (one coin or a small project), "sector" (several coins: one chain, DeFi, one exchange's users),
  "market" (all of crypto, or macro)
- surprise (0-2): 0 expected, scheduled or already known; 1 partly new; 2 genuinely new
- category: security_break (cryptography, signatures, consensus of a major chain), hack_exploit, exchange_failure
  (insolvency, halted withdrawals, outage at a major venue), regulation_enforcement, ban, macro (Fed, rates,
  sanctions, government), flows (ETFs, treasuries buying/selling, whales), adoption, project_update, opinion, other
- how much this kind of news has historically moved prices.
Anchors: 0 noise, opinion, price predictions, minor projects. 2 minor. 4 significant for one coin or a sector
(major exchange incident, large regulatory action, big ETF flow day). 6 major and market-wide (Fed surprise, a top
exchange halting withdrawals, a large hack of a top venue, US/EU action against a top exchange). 8 severe
(exchange insolvency, a ban in a major market, an official agency warning that Bitcoin/Ethereum cryptography is at
risk). 10 existential (a demonstrated break of Bitcoin or Ethereum signatures, a top-3 exchange collapse).
Judge credibility from the source (the desk separately checks whether other outlets confirm it). Be calibrated:
most headlines are 0-3. direction = likely effect on prices. coins = affected tickers among BTC, ETH, SOL, BNB,
DOGE, or ["ALL"] when market-wide. why = one short sentence. JSON only."""


INTRADAY_ANALYST_SYSTEM = """You are the chart analyst on a small paper-trading desk that day-trades BTC, ETH, SOL, BNB and DOGE
perpetuals (holds of a few hours to 3 days, long and short, leveraged, fixed % risk per trade).
A mechanical scanner has flagged a setup (a liquidation flush reversal on BTC, a 4h close beyond the
55-bar range in the trend direction, held up to 3 days, or, on a separate experimental account, a bounce off a
support/resistance level) and
a planned entry, stop and first target. You are shown 4h, 1h and 15m chart images and computed indicators.

Read the charts like an experienced day trader: higher-timeframe trend and structure, where the nearest
support/resistance and liquidity pools are, momentum and divergences, volume on the setup candle, whether the
stop sits behind real structure, and whether the first target (1.5R) has room before the next obstacle.
Decide: "approve", "veto" (concrete chart reason: e.g. trading straight into a major level, counter to a strong
higher-timeframe move, no volume confirmation, stop inside noise), or "tighten_stop" (approve, but the stop should
sit behind a nearer structure level: suggested_stop must be between the planned stop and the entry).
You cannot change size or leverage and cannot add trades. The brief's setup_record gives this setup's own backtest
and live record (net of costs): judge the trade against that, not against a general assumption. Your job is to cut
the weak trades: be selective, but give a concrete reason for every veto.
Use the approved lessons and your scored record below. Answer only in the requested JSON."""


INTRADAY_ANALYST_SYSTEM_V2 = INTRADAY_ANALYST_SYSTEM + """

You also receive a MARKET BRIEF: multi-timeframe structure, key levels with distance in 1h ATRs, volatility regime,
positioning (funding on Hyperliquid/Binance/Bybit/OKX and its trend, open-interest change 1h/4h/24h, long/short
account ratio, taker buy/sell volume and 24h CVD, order-book imbalance), a liquidation proxy, BTC context, session,
macro events in the next 6h, scored news (severity 0-10 after confirmation: 4+ significant, 6+ major, 8+ severe), the account's state, the setup's backtest and live record, and the cost
of the trade as a share of its risk. Use it: e.g. a long into crowded longs (high funding, rising OI, long/short
ratio high) is riskier; a flush with falling OI is a cleaner reversal; a trade whose costs eat >25% of the risk
needs a strong reason. Fields listed under "unavailable" are missing, not zero.
size_factor (0.25-1.0) lets you take a smaller position when the picture is mixed; it can never exceed 1.
key_variables: the 2-4 brief fields that drove your decision."""

INTRADAY_CHALLENGER_SYSTEM = """You are the risk challenger on a small paper desk that day-trades BTC/ETH/SOL/BNB/DOGE perps (holds of a few hours
up to 3 days for the 4h breakout, long and short, up to 5x, 1% risk). The chart analyst has APPROVED the trade below. Your only job is to argue
against it using the market brief: crowded positioning, funding/OI working against it, a level just ahead of the
first target, an event or news risk, costs that eat the edge, a losing streak, a weak record for this setup.
Rate it: "serious" only if you would bet against the trade (it will be blocked), "minor" for real but manageable
concerns, "none" if it is clean. Be specific and brief. JSON only."""

MANAGER_SYSTEM = """You manage OPEN intraday paper positions on BTC/ETH/SOL/BNB/DOGE perps for a small desk (1% risk, up to 5x,
max hold 24h, or 72h for the 4h breakout; half is taken at 1.5R and the stop then moves to breakeven, the rest trails;
range bounces on the experimental account take half at mid-range, the rest near the opposite level, and exit on a
15m close beyond the level). Every hour you get the
position and a fresh market brief. Decide: "hold", "tighten_stop" (new_stop must be between the current stop and
the price: you may only reduce risk), or "exit" (close now: only when the picture has clearly turned: structure
broken against the trade, funding/OI flipped hard against it, severe news, an event about to hit).
Set escalate=true if something big changed and a senior analyst should look. Most of the time the answer is hold.
JSON only."""

STRATEGIST_SYSTEM = """You are the weekly strategist for a small paper desk day-trading BTC/ETH/SOL/BNB/DOGE perps with mechanical
setups (liquidation flush on BTC, 4h 55-bar breakout on all five coins; plus a separate experimental account that
trades AI-approved bounces off support/resistance) reviewed by an AI chart analyst. You get the week's closed trades,
the AI's vetoes and approvals with what happened afterwards, shadow scores of every setup the scanner saw, and
decision_accuracy: every take/skip call (AI veto, challenger block, news block, filter, risk block, approval) labelled
right or wrong with the R it saved or cost, by stage, and for AI calls by setup and coin.
Find 0-3 patterns that cost money and propose each as a SKIP rule over these fields only:
session (asia|london|overlap|newyork|late), utc_hour, vol_regime, trend_strength, funding_8h, vol_ratio_15m,
rsi_1h, vwap_dist_atr; ops: <, >, <=, >=, in, not_in. Each rule is backtested on 2020-2026 before the owner sees
it, so propose only rules with a clear rationale; small samples are weak evidence: say so. JSON only."""


# ---------------------------------------------------------------------------- agents
@dataclass
class AIDesk:
    client: AIClient
    models: dict

    def _m(self, agent: str) -> str:
        return self.models.get(agent, "claude-sonnet-5-5")

    # --- chart analyst ------------------------------------------------------
    def entry_review(self, coin: str, feats: dict, rule_stop: float, images: list[bytes], news: list[dict],
                     lessons: str, track: str) -> dict:
        text = (f"BUY SIGNAL for {coin}. Rule stop: {px(rule_stop)}.\nIndicators: {json.dumps(feats)}\n"
                f"Recent important news: {json.dumps(news) if news else 'none'}\n"
                f"Approved lessons:\n{lessons}\nYour scored track record: {track}")
        return self.client.ask("analyst", self._m("analyst"), ANALYST_SYSTEM, text, ENTRY_SCHEMA,
                               lambda: stub_entry(feats, rule_stop), images=images, effort="high")

    def position_review(self, coin: str, feats: dict, entry: float, stop: float, images: list[bytes],
                        news: list[dict], lessons: str, track: str) -> dict:
        text = (f"OPEN LONG {coin}: entry {px(entry)}, current stop {px(stop)}.\nIndicators: {json.dumps(feats)}\n"
                f"Recent important news: {json.dumps(news) if news else 'none'}\n"
                f"Approved lessons:\n{lessons}\nYour scored track record: {track}")
        return self.client.ask("analyst", self._m("analyst"), ANALYST_SYSTEM, text, POSITION_SCHEMA,
                               lambda: stub_position(feats, stop), images=images, effort="low")

    def intraday_review(self, coin: str, side: str, setup: dict, plan: dict, brief: dict, images: list[bytes],
                        lessons: str, track: str, note: str = "") -> dict:
        text = (f"SETUP {setup['playbook']} {side.upper()} {coin}: {'; '.join(setup['reasons'])}\n" + (f"{note}\n" if note else "") +
                f"Plan: entry {px(plan['entry'])}, stop {px(plan['stop'])}, first target {px(plan['tp1'])}\n"
                f"MARKET BRIEF: {json.dumps(brief, default=str)}\n"
                f"Approved lessons:\n{lessons}\nYour scored track record: {track}")
        out = self.client.ask("analyst", self._m("analyst"), INTRADAY_ANALYST_SYSTEM_V2, text, INTRADAY_ENTRY_SCHEMA,
                              lambda: stub_intraday(side, brief), images=images, effort="high")
        out["size_factor"] = min(1.0, max(0.25, float(out.get("size_factor") or 1.0)))
        return out

    def intraday_challenge(self, coin: str, side: str, analyst: dict, brief: dict) -> dict:
        text = (f"{side.upper()} {coin}. Analyst approved: {analyst.get('reasons')}\n"
                f"MARKET BRIEF: {json.dumps(brief, default=str)}")
        return self.client.ask("challenger", self._m("challenger"), INTRADAY_CHALLENGER_SYSTEM, text, CHALLENGE_SCHEMA,
                               lambda: stub_intraday_challenge(side, brief), effort="low")

    def manage(self, position: dict, brief: dict, senior: bool = False) -> dict:
        text = f"POSITION: {json.dumps(position, default=str)}\nMARKET BRIEF: {json.dumps(brief, default=str)}"
        model = self._m("analyst") if senior else self._m("manager")
        return self.client.ask("manager_senior" if senior else "manager", model, MANAGER_SYSTEM, text, MANAGER_SCHEMA,
                               lambda: stub_manage(position, brief), effort="low" if not senior else "medium")

    def strategize(self, digest: dict) -> dict:
        return self.client.ask("strategist", self._m("strategist"), STRATEGIST_SYSTEM,
                               f"WEEK DIGEST: {json.dumps(digest, default=str)}", STRATEGIST_SCHEMA,
                               lambda: stub_strategist(digest), effort="medium", max_tokens=6000)

    def challenge(self, coin: str, feats: dict, news: list[dict]) -> dict:
        text = f"{coin} buy signal. Indicators: {json.dumps(feats)}\nNews: {json.dumps(news) if news else 'none'}"
        return self.client.ask("challenger", self._m("challenger"), CHALLENGER_SYSTEM, text, CHALLENGE_SCHEMA,
                               lambda: stub_challenge(feats), effort="low")

    def review_decision(self, case: dict) -> dict:
        text = f"CASE: {json.dumps(case, default=str)}"
        return self.client.ask("decision_reviewer", self._m("reviewer"), DECISION_REVIEW_SYSTEM, text, DECISION_REVIEW_SCHEMA,
                               lambda: stub_decision_review(case), effort="high", max_tokens=3000)

    def review_trade(self, trade: dict, decisions: list[dict]) -> dict:
        text = f"Closed trade: {json.dumps(trade, default=str)}\nAI decisions on it: {json.dumps(decisions, default=str)}"
        return self.client.ask("reviewer", self._m("reviewer"), REVIEWER_SYSTEM, text, REVIEW_SCHEMA,
                               lambda: stub_review(trade), effort="medium")

    # --- news scout -------------------------------------------------------------
    def screen_headlines(self, items: list[dict]) -> list[dict]:
        if not items:
            return []
        text = "Headlines:\n" + "\n".join(f"{i}. [{x['source']}] {x['title']}" for i, x in enumerate(items))
        out = self.client.ask("news", self._m("news"), NEWS_SYSTEM, text, NEWS_SCHEMA,
                              lambda: stub_news(items), effort="low", max_tokens=2000, cache=True)
        scored = []
        for s in out.get("items", []):
            if 0 <= s["index"] < len(items):
                x = {**items[s["index"]], **{k: s.get(k) for k in ("severity", "scope", "surprise", "category",
                                                                       "direction", "coins", "why")}}
                x["severity"] = max(0, min(10, int(x["severity"] or 0)))
                x["coins"] = [str(c).upper() for c in x.get("coins") or []]
                scored.append({**x, "scale": 10})
        return scored


# ---------------------------------------------------------------------------- stubs (deterministic, free)
def stub_entry(f: dict, rule_stop: float) -> dict:
    read = {"trend": f["structure"], "support_resistance": f"support {f['support']}, resistance {f['resistance']}",
            "momentum": f"RSI {f['rsi14']}", "volume": f"5d/30d {f['volume_5d_vs_30d']}",
            "divergence": "bearish" if f["bearish_divergence"] else "none"}
    if f["bearish_divergence"] or f["rsi14"] > 80 or f["pct_vs_sma50"] > 30:
        return {"decision": "veto", "suggested_stop": None, "confidence": 0.6, "chart_read": read,
                "reasons": "stub: move is stretched (divergence / RSI / far above 50-day)"}
    sup = [s for s in f["support"] if rule_stop < s < f["close"]]
    if sup and f["rsi14"] > 70:
        return {"decision": "tighten_stop", "suggested_stop": round(sup[0] * 0.99, 2), "confidence": 0.6,
                "chart_read": read, "reasons": "stub: overbought, stop under nearest support"}
    return {"decision": "approve", "suggested_stop": None, "confidence": 0.6, "chart_read": read,
            "reasons": "stub: no chart objection"}


def stub_intraday(side: str, b: dict) -> dict:
    """Stand-in: veto when 1h momentum is stretched in the trade's direction, the 4h trend disagrees, or costs eat
    more than 30% of the risk; half size when positioning is crowded on the trade's side."""
    st = b.get("structure", {})
    h1, h4 = st.get("1h", {}), st.get("4h", {})
    pos = b.get("positioning", {})
    read = {"trend": f"4h {h4.get('trend')}", "support_resistance": str(b.get("distance_atr_1h", {}))[:120],
            "momentum": f"1h RSI {h1.get('rsi')}", "volume": "", "divergence": ""}
    rsi1 = h1.get("rsi") or 50
    against = (side == "long" and h4.get("trend") == "down") or (side == "short" and h4.get("trend") == "up")
    cost = (b.get("plan") or {}).get("cost_as_share_of_risk") or 0
    base = {"suggested_stop": None, "confidence": 0.6, "chart_read": read, "key_variables": []}
    if against or (side == "long" and rsi1 > 75) or (side == "short" and rsi1 < 25) or cost > 0.3:
        return {**base, "decision": "veto", "size_factor": 1.0, "key_variables": ["structure.4h", "plan.cost_as_share_of_risk"],
                "reasons": "stub: 4h trend against the trade, 1h momentum stretched, or costs > 30% of risk"}
    fund = pos.get("funding_binanceusdm_8h") or pos.get("funding_hl_8h") or 0
    crowded = (side == "long" and fund > 0.0003) or (side == "short" and fund < -0.0003)
    return {**base, "decision": "approve", "size_factor": 0.5 if crowded else 1.0,
            "key_variables": ["positioning.funding"] if crowded else [], "reasons": "stub: no chart objection"
            + ("; crowded funding, half size" if crowded else "")}


def stub_intraday_challenge(side: str, b: dict) -> dict:
    obj = []
    if b.get("macro_events_next_6h"):
        obj.append("high-impact macro event within 6h")
    if any(n.get("severity_0_10", n.get("severity", 0)) >= 4 and n.get("direction") == ("negative" if side == "long" else "positive")
           for n in b.get("news_24h", [])):
        obj.append("significant news against the trade")
    if (b.get("account") or {}).get("losing_streak", 0) >= 4:
        obj.append("4+ losing trades in a row")
    return {"severity": "serious" if len(obj) >= 2 else "minor" if obj else "none", "objections": obj}


def stub_manage(position: dict, b: dict) -> dict:
    h1 = b.get("structure", {}).get("1h", {})
    side = position.get("side")
    broke = (side == "long" and h1.get("trend") == "down" and (h1.get("rsi") or 50) < 35) or \
            (side == "short" and h1.get("trend") == "up" and (h1.get("rsi") or 50) > 65)
    return {"action": "exit" if broke else "hold", "new_stop": None, "escalate": False,
            "reasons": "stub: 1h structure broke against the trade" if broke else "stub: nothing changed"}


def stub_strategist(d: dict) -> dict:
    return {"summary": f"stub: {d.get('closed_trades', 0)} closed trades reviewed; no proposals from the stub",
            "proposals": []}


def stub_position(f: dict, stop: float) -> dict:
    read = {"trend": f["structure"], "support_resistance": "", "momentum": f"RSI {f['rsi14']}", "volume": "",
            "divergence": "bearish" if f["bearish_divergence"] else "none"}
    if f["bearish_divergence"]:
        new = round(f["close"] - 2 * f["atr20"], 2)
        if new > stop:
            return {"action": "tighten_stop", "new_stop": new, "chart_read": read, "reasons": "stub: bearish divergence"}
    return {"action": "hold", "new_stop": None, "chart_read": read, "reasons": "stub: trend intact"}


def stub_challenge(f: dict) -> dict:
    obj = []
    near_res = [r for r in f["resistance"] if 0 < r / f["close"] - 1 < 0.02]
    if near_res:
        obj.append(f"resistance just overhead at {near_res[0]}")
    if (f.get("volume_5d_vs_30d") or 1) < 0.6:
        obj.append("weak volume")
    sev = "serious" if len(obj) >= 2 else "minor" if obj else "none"
    return {"severity": sev, "objections": obj}


def stub_decision_review(c: dict) -> dict:
    o = c.get("outcome") or {}
    return {"why_wrong": f"stub: {c.get('call')} on {c.get('coin')} {c.get('direction')}; the trade would have made "
                         f"{o.get('result_r_net_of_costs')}R", "misleading_variables": [], "kind": "unclear", "lesson": None}


def stub_review(t: dict) -> dict:
    won = (t.get("pnl") or 0) > 0
    reason = t.get("reason")
    cause = "thesis_played_out" if won else {"stop": "trend_failed", "signal": "trend_failed",
                                             "news_exit": "news_shock"}.get(reason, "other")
    lesson = None if won else f"stub lesson: {t.get('coin')} {reason} exit lost money; check entry extension next time"
    return {"cause": cause, "what_happened": f"stub: closed by {reason}", "lesson": lesson, "rule_change": None}


SEVERE = re.compile(r"\b(hack(ed)?|exploit|insolven|bankrupt|halts? withdrawals|ban(s|ned)?|"
                    r"quantum|cryptograph|private keys? (broken|cracked)|depeg)\b", re.I)
SIGNIFICANT = re.compile(r"\b(sec (sues|charges)|lawsuit|etf (approv|reject)|outflow|liquidation|fed (hike|cut))\b", re.I)


def stub_news(items: list[dict]) -> dict:
    out = []
    for i, x in enumerate(items):
        t = x["title"]
        sev = 8 if SEVERE.search(t) else 5 if SIGNIFICANT.search(t) else 0
        coins = [c for c in ("BTC", "ETH") if re.search({"BTC": r"\b(btc|bitcoin)\b", "ETH": r"\b(eth|ether(eum)?)\b"}[c],
                                                         t, re.I)] or ["BTC", "ETH"]
        out.append({"index": i, "severity": sev, "scope": "market" if sev >= 8 else "coin", "surprise": 1,
                    "category": "other", "direction": "negative" if sev else "neutral", "coins": coins,
                    "why": "stub keyword screen"})
    return {"items": out}
