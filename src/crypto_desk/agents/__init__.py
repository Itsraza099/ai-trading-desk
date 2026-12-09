"""Agent desk. Milestones 1-5 run with deterministic STUB agents (no API calls, no cost).

Live Claude agents (milestone 6) plug into the same interfaces. They return data only;
the risk layer and executor are plain code that agents cannot override.
"""
from __future__ import annotations

from dataclasses import dataclass

from .stubs import StubAnalyst, StubChallenger, StubChecker, StubNewsScout, StubReviewer


@dataclass
class Desk:
    analyst: object
    challenger: object
    checker: object
    news: object
    reviewer: object
    mode: str


def build_agents(agent_cfg: dict, scanner_cfg: dict, plan_opts: dict | None = None) -> Desk:
    mode = agent_cfg.get("mode", "stub")
    if mode == "stub":
        return Desk(StubAnalyst(plan_opts), StubChallenger(), StubChecker(scanner_cfg), StubNewsScout(), StubReviewer(), "stub")
    raise NotImplementedError(
        "agents.mode=live arrives in milestone 6, after ANTHROPIC_API_KEY is in .env and the owner approves. "
        "Set agents.mode: stub for now.")
