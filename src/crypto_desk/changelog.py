"""Change log: every change the bot makes to its own behaviour (auto-applied skip-rules, approved or removed
rules and lessons, self-healing actions) is appended here with how to undo it. Shown on the dashboard."""
from __future__ import annotations

import json
import time
from pathlib import Path


def path(root: Path) -> Path:
    return Path(root) / "data" / "changelog.jsonl"


def log(root: Path, kind: str, what: str, detail: dict | None = None, undo: str | None = None) -> dict:
    e = {"ts": int(time.time() * 1000), "kind": kind, "what": what, "detail": detail or {}, "undo": undo}
    p = path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("a") as f:
        f.write(json.dumps(e, default=str) + "\n")
    return e


def read(root: Path, limit: int = 100) -> list[dict]:
    p = path(root)
    if not p.exists():
        return []
    out = []
    for line in p.read_text().splitlines()[-limit:]:
        try:
            out.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return out[::-1]
