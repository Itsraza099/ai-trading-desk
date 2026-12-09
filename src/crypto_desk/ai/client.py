"""AI client: one place for every Claude call, with spend tracking and a hard monthly cap.

mode: stub -> no network, each agent supplies a deterministic stand-in answer, cost 0.
mode: live -> Anthropic Messages API (key from ANTHROPIC_API_KEY in .env; this code never reads or prints it
              itself, the SDK picks it up). Structured JSON output, cached system prompts, refusal fallback on
              Sonnet. Every call's tokens and cost are logged; once the month's spend reaches the cap, calls stop
              (BudgetExceeded) and the desk falls back to the plain rule.
"""
from __future__ import annotations

import base64
import json
import logging
import sqlite3
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

log = logging.getLogger(__name__)

# USD per million tokens (Anthropic first-party, Dec 2026): input, output, cache read, cache write (5-min)
PRICES = {
    "claude-sonnet-5-5": (2.00, 10.00, 0.10, 2.50),
    "claude-haiku-5-5": (0.10, 0.50, 0.01, 0.125),
    "claude-opus-5-5": (4.00, 20.00, 0.20, 5.00),
}
FALLBACK_BETA = "server-side-fallback-2026-07-01"


class BudgetExceeded(RuntimeError):
    pass


class AIError(RuntimeError):
    pass


def cost_usd(model: str, usage: dict) -> float:
    pi, po, pr, pw = PRICES.get(model, PRICES["claude-sonnet-5-5"])
    return (usage.get("input_tokens", 0) * pi + usage.get("output_tokens", 0) * po
            + usage.get("cache_read_input_tokens", 0) * pr + usage.get("cache_creation_input_tokens", 0) * pw) / 1e6


class AIClient:
    def __init__(self, cfg: dict, db_path: Path, sdk_client=None, notify: Callable[[str, str], None] | None = None):
        self.cfg = cfg or {}
        self.notify = notify          # (subject, body) -> alert; used for the 80% / 100% cap warnings
        self.mode = self.cfg.get("mode", "stub")
        self.cap = float(self.cfg.get("monthly_cap_usd", 0) or 0)
        self.db = sqlite3.connect(str(db_path))
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS ai_usage (ts INTEGER, month TEXT, agent TEXT, model TEXT, mode TEXT,
            input_tokens INTEGER, output_tokens INTEGER, cache_read INTEGER, cache_write INTEGER, cost_usd REAL,
            ok INTEGER, note TEXT);
        CREATE TABLE IF NOT EXISTS ai_cap_alerts (month TEXT, level INTEGER, PRIMARY KEY (month, level));""")
        self._sdk = sdk_client

    # --- budget -------------------------------------------------------------
    @staticmethod
    def month(ts_ms: int | None = None) -> str:
        t = datetime.fromtimestamp((ts_ms or time.time() * 1000) / 1000, timezone.utc)
        return t.strftime("%Y-%m")

    def spent_this_month(self) -> float:
        r = self.db.execute("SELECT COALESCE(SUM(cost_usd),0) FROM ai_usage WHERE month=?", (self.month(),)).fetchone()
        return float(r[0])

    def budget_left(self) -> float:
        return max(0.0, self.cap - self.spent_this_month()) if self.mode == "live" else float("inf")

    def _log(self, agent, model, usage, cost, ok, note=""):
        self.db.execute("INSERT INTO ai_usage VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
                        (int(time.time() * 1000), self.month(), agent, model, self.mode,
                         usage.get("input_tokens", 0), usage.get("output_tokens", 0),
                         usage.get("cache_read_input_tokens", 0), usage.get("cache_creation_input_tokens", 0),
                         cost, int(ok), note[:300]))
        self.db.commit()
        if self.mode == "live" and self.cap > 0 and cost > 0:
            self._check_thresholds()

    def _check_thresholds(self):
        spent = self.spent_this_month()
        for level in (80, 100):
            if spent >= self.cap * level / 100:
                cur = self.db.execute("INSERT OR IGNORE INTO ai_cap_alerts VALUES (?,?)", (self.month(), level))
                self.db.commit()
                if cur.rowcount and self.notify:
                    msg = (f"AI spend this month is {spent:.2f} USD, {level}% of the {self.cap:.2f} USD cap."
                           + (" All AI calls are now stopped; the AI accounts follow their plain rules until next month."
                              if level == 100 else " Calls stop automatically at 100%."))
                    try:
                        self.notify(f"AI spend {level}% of cap", msg)
                    except Exception:  # noqa: BLE001
                        log.warning("cap alert failed")

    def spend_summary(self) -> dict:
        rows = self.db.execute("SELECT agent, COUNT(*), SUM(cost_usd) FROM ai_usage WHERE month=? GROUP BY agent",
                               (self.month(),)).fetchall()
        return {"month": self.month(), "mode": self.mode, "cap_usd": self.cap,
                "spent_usd": round(self.spent_this_month(), 4),
                "by_agent": {a: {"calls": n, "usd": round(c or 0, 4)} for a, n, c in rows}}

    # --- the call -------------------------------------------------------------
    def ask(self, agent: str, model: str, system: str, text: str, schema: dict, stub: Callable[[], dict],
            images: list[bytes] = (), effort: str = "medium", max_tokens: int = 4000, cache: bool = False) -> dict:
        """Return the agent's JSON answer. Stub mode: stub(). Live: Claude with output constrained to `schema`."""
        if self.mode != "live":
            out = stub()
            self._log(agent, model, {}, 0.0, True, "stub")
            return out
        if self.cap <= 0 or self.spent_this_month() >= self.cap:
            raise BudgetExceeded(f"monthly AI cap {self.cap} USD reached ({self.spent_this_month():.2f} spent)")
        content = [{"type": "image", "source": {"type": "base64", "media_type": "image/png",
                                                 "data": base64.standard_b64encode(img).decode()}} for img in images]
        content.append({"type": "text", "text": text})
        params = dict(
            model=model, max_tokens=max_tokens,
            # cache only agents called again within the 5-minute cache life (news batches); for the rest a cache
            # write costs 25% extra and is never read back
            system=[{"type": "text", "text": system, **({"cache_control": {"type": "ephemeral"}} if cache else {})}],
            messages=[{"role": "user", "content": content}],
            output_config={"effort": effort, "format": {"type": "json_schema", "schema": schema}},
        )
        client = self._client()
        try:
            if model.startswith("claude-sonnet-5-5"):
                resp = client.beta.messages.create(betas=[FALLBACK_BETA], fallbacks="default", **params)
            else:
                resp = client.messages.create(**params)
        except Exception as e:  # noqa: BLE001 - logged and surfaced; the desk falls back to the plain rule
            self._log(agent, model, {}, 0.0, False, f"{type(e).__name__}: {e}")
            raise AIError(f"{agent}: {type(e).__name__}") from e
        u = resp.usage
        usage = {k: int(getattr(u, k, 0) or 0) for k in
                 ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")}
        c = cost_usd(model, usage)
        if resp.stop_reason == "refusal":
            self._log(agent, model, usage, c, False, "refusal")
            raise AIError(f"{agent}: model declined")
        if resp.stop_reason == "max_tokens":
            self._log(agent, model, usage, c, False, "max_tokens")
            raise AIError(f"{agent}: answer cut off")
        txt = next((b.text for b in resp.content if b.type == "text"), "")
        try:
            out = json.loads(txt)
        except json.JSONDecodeError as e:
            self._log(agent, model, usage, c, False, "bad json")
            raise AIError(f"{agent}: bad JSON") from e
        self._log(agent, model, usage, c, True)
        return out

    def _client(self):
        if self._sdk is None:
            import anthropic
            self._sdk = anthropic.Anthropic(max_retries=2, timeout=120.0)
        return self._sdk
