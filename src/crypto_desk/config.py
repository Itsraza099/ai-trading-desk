"""Config loading. config/config.yaml holds settings; .env holds secrets."""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

import yaml
from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parents[2]


@dataclass(frozen=True)
class RiskProfile:
    name: str
    risk_per_trade: float
    leverage: float
    max_leverage: float
    min_stop_to_liq_fraction: float
    max_positions: int
    daily_loss_stop: float
    weekly_loss_pause: float
    kill_switch_drawdown: float
    news_blackout_minutes: int
    min_reward_risk: float = 1.5


@dataclass
class Config:
    raw: dict
    root: Path = ROOT

    @property
    def venue_name(self) -> str:
        return self.raw.get("venue", "hyperliquid")

    @property
    def venue(self) -> dict:
        return self.raw["venues"][self.venue_name]

    @property
    def symbols(self) -> list[str]:
        return self.raw.get("symbols") or self.venue["symbols"]

    @property
    def exchange(self) -> str:
        return self.venue["exchange"]

    @property
    def timeframes(self) -> list[str]:
        return self.raw["timeframes"]

    def path(self, key: str) -> Path:
        p = Path(self.raw["paths"][key])
        return p if p.is_absolute() else self.root / p

    @property
    def sim(self) -> dict:
        """Simulator settings merged with the venue's fees, funding schedule and minimum order value."""
        v = self.venue
        return {**{k: v[k] for k in ("maker_fee", "taker_fee", "funding_hours_utc", "funding_period_h", "min_notional")
                   if k in v}, **self.raw["simulator"]}

    @property
    def scanner(self) -> dict:
        return self.raw["scanner"]

    @property
    def agents(self) -> dict:
        return self.raw["agents"]

    def risk_profile(self, name: str) -> RiskProfile:
        return RiskProfile(name=name, **self.raw["risk_profiles"][name])

    @property
    def accounts(self) -> dict[str, dict]:
        return self.raw["accounts"]

    def events(self) -> list[tuple[str, datetime]]:
        p = self.path("events")
        if not p.exists():
            return []
        data = yaml.safe_load(p.read_text()) or {}
        out = []
        for e in data.get("events") or []:
            t = datetime.fromisoformat(str(e["time"]).replace("Z", "+00:00"))
            if t.tzinfo is None:
                t = t.replace(tzinfo=timezone.utc)
            out.append((e.get("name", "event"), t))
        return out


def load_config(path: str | Path | None = None) -> Config:
    load_dotenv(ROOT / ".env")
    p = Path(path) if path else ROOT / "config" / "config.yaml"
    raw = yaml.safe_load(p.read_text())
    cfg = Config(raw=raw)
    return cfg


def secret(name: str) -> str | None:
    v = os.environ.get(name)
    return v or None
