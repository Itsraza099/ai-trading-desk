"""Missed-run watchdog: alert on Telegram when a scheduled job stops running, and again when it recovers.

Runs on its own timer (every 30 minutes on the server). It only reads the paper databases; it never trades.
One alert per incident: state is kept in data/watchdog.json so a long outage doesn't spam.
"""
from __future__ import annotations

import json
import time
from pathlib import Path

from .alerts import Alerter
from .dashboard.data import Data


def check(cfg, alerter: Alerter | None = None, now_ms: int | None = None, heal_kw: dict | None = None) -> dict:
    data_dir = cfg.root / "data"
    d = Data(data_dir, cfg.raw, now_ms)
    state_file = Path(data_dir) / "watchdog.json"
    try:
        state = json.loads(state_file.read_text())
    except (OSError, ValueError):
        state = {}
    al = alerter or Alerter(cfg.raw.get("alerts", {}), prefix="[crypto-desk watchdog]")
    sent = []
    for j in d.heartbeat():
        job, was_late = j["job"], state.get(j["job"], {}).get("late", False)
        late = j["status"] == "late"
        if late and not was_late:
            ago = "never" if not j["last"] else f"{(d.now - j['last']) / 60000:.0f} min ago"
            al.send(f"{job} job missed", f"The {job} job hasn't run on schedule (last run {ago}, expected every "
                    f"{j['interval_s'] // 60} min). Restarting it automatically; you'll get another message if that "
                    f"doesn't work. Logs: journalctl -u crypto-desk-{job} -n 50")
            sent.append(f"{job}: missed")
        elif was_late and not late:
            al.send(f"{job} job back", f"The {job} job is running on schedule again.")
            sent.append(f"{job}: recovered")
        state[job] = {"late": late, "last": j["last"], "checked": d.now}
    # self-healing (health.py): restart missed/failed jobs, revive the dashboard, prune disk; alert what can't heal
    from .health import check_server
    late = [j["job"] for j in d.heartbeat() if j["status"] == "late"]
    try:
        hs = check_server(cfg.root, late, cfg.raw, ai_spend=d.ai_spend(), **(heal_kw or {}))
    except Exception as e:  # noqa: BLE001
        hs = {"healed": [], "problems": [f"health check crashed: {type(e).__name__}: {e}"]}
    if hs["healed"]:
        sent.append("healed: " + "; ".join(hs["healed"]))
    new = [p for p in hs["problems"] if p not in state.get("_problems", [])]
    if new:
        al.send("Needs attention", "The bot could not fix this by itself:\n- " + "\n- ".join(new))
        sent.append("problems: " + "; ".join(new))
    state["_problems"] = hs["problems"]
    state_file.write_text(json.dumps(state, indent=1))
    return {"checked": [j["job"] for j in d.heartbeat()], "alerts": sent, "health": hs, "time": int(time.time())}
