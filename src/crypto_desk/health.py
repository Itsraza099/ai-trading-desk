"""Self-healing. Two parts:

1. Desk state checks, run at the end of every intraday cycle: stale or orphaned resting orders are cancelled
   (an order for a coin the account already holds would break the one-position-per-coin rule); anything that
   can't be fixed safely (a duplicate position, a position without a stop, a broken balance) is alerted, never
   "fixed" by trading.
2. Server checks, run by the watchdog every 30 minutes: a missed scheduled job is started again (and its timer
   re-enabled), failed services are reset and restarted, the dashboard is restarted if it stops answering,
   old chart images and logs are pruned when the disk fills up, and low memory or a nearly-spent AI budget is
   reported. Whatever it can't heal goes to Telegram.

What already heals itself elsewhere: data calls retry with backoff (feed.py); a coin whose data fails is skipped
and its missed candles are replayed on the next run; if the AI fails or the monthly cap is hit, AI accounts fall
back to the plain rules plan. Every heal is written to the change log (data/changelog.jsonl) and data/health.json.
Risk limits, leverage and position caps are never touched.
"""
from __future__ import annotations

import json
import math
import shutil
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

from . import changelog


def _write(root: Path, key: str, value):
    p = Path(root) / "data" / "health.json"
    try:
        d = json.loads(p.read_text())
    except (OSError, ValueError):
        d = {}
    d[key] = value
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(d, indent=1, default=str))


def load(root: Path) -> dict:
    try:
        return json.loads((Path(root) / "data" / "health.json").read_text())
    except (OSError, ValueError):
        return {}


# ------------------------------------------------------------------------------ 1) desk state
def check_desk(accounts: dict, now_ms: int, root: Path | None = None) -> dict:
    healed, problems = [], []
    for name, acct in accounts.items():
        held = {p.symbol for p in acct.positions}
        for o in list(acct.orders):
            why = ("expired" if o.expires_ts and o.expires_ts < now_ms
                   else "coin already held" if o.symbol in held else None)
            if why:
                acct.orders.remove(o)
                healed.append(f"{name}: cancelled {o.side} {o.symbol.split('/')[0]} order ({why})")
        seen = set()
        for p in acct.positions:
            if p.symbol in seen:
                problems.append(f"{name}: two open positions on {p.symbol.split('/')[0]}")
            seen.add(p.symbol)
            if not p.stop or not math.isfinite(p.stop):
                problems.append(f"{name}: {p.symbol.split('/')[0]} position has no valid stop")
        if not math.isfinite(acct.balance) or acct.balance < 0:
            problems.append(f"{name}: balance is {acct.balance}")
    if root is not None:
        for h in healed:
            changelog.log(root, "heal", h)
        _write(root, "desk", {"checked": now_ms, "healed": healed, "problems": problems})
    return {"healed": healed, "problems": problems}


# ------------------------------------------------------------------------------ 2) server
def _sh(cmd: list[str]) -> tuple[int, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
        return r.returncode, (r.stdout + r.stderr).strip()
    except (OSError, subprocess.TimeoutExpired) as e:
        return 1, str(e)


def _http_ok(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=15) as r:
            return r.status == 200
    except Exception:  # noqa: BLE001
        return False


def check_server(root: Path, late_jobs: list[str], cfg: dict, sh=_sh, http_ok=_http_ok, now_ms: int | None = None,
                 ai_spend: dict | None = None) -> dict:
    """Heal what can be healed; return what still needs a human."""
    now_ms = now_ms or int(time.time() * 1000)
    h = cfg.get("health") or {}
    can_systemctl = h.get("self_heal", True) and (sys.platform.startswith("linux") or sh is not _sh)
    healed, problems = [], []

    if can_systemctl:
        for job in late_jobs:                                  # a missed run: start it now, make sure the timer is on
            code, _ = sh(["sudo", "-n", "systemctl", "start", "--no-block", f"crypto-desk-{job}.service"])
            tcode, out = sh(["systemctl", "is-active", f"crypto-desk-{job}.timer"])
            if out.strip() != "active":
                sh(["sudo", "-n", "systemctl", "enable", "--now", f"crypto-desk-{job}.timer"])
            (healed if code == 0 else problems).append(f"{job}: missed run {'restarted' if code == 0 else 'could not be restarted'}")
        code, out = sh(["systemctl", "list-units", "--failed", "--plain", "--no-legend", "crypto-desk-*"])
        for line in out.splitlines():
            unit = line.split()[0] if line.split() else ""
            if unit.startswith("crypto-desk-"):
                sh(["sudo", "-n", "systemctl", "reset-failed", unit])
                c, _ = sh(["sudo", "-n", "systemctl", "start", "--no-block", unit])
                (healed if c == 0 else problems).append(f"{unit}: had failed, {'restarted' if c == 0 else 'restart failed'}")
        _, installed = sh(["systemctl", "list-unit-files", "--no-legend", "crypto-desk-watcher.service"])
        if h.get("watcher", True) and installed.strip():   # real-time watcher: restart it if it's down or silent
            code, out = sh(["systemctl", "is-active", "crypto-desk-watcher.service"])
            beat = (load(root).get("watcher") or {}).get("alive") or 0
            if out.strip() != "active" or now_ms - beat > 5 * 60_000:
                c, _ = sh(["sudo", "-n", "systemctl", "restart", "crypto-desk-watcher.service"])
                (healed if c == 0 else problems).append(f"real-time watcher {'was down, restarted' if c == 0 else 'down and could not restart'}")
        url = h.get("dashboard_url", "http://127.0.0.1:8791/api/now")
        if h.get("check_dashboard", True) and not http_ok(url):
            sh(["sudo", "-n", "systemctl", "restart", "crypto-desk-dashboard"])
            time.sleep(0 if sh is not _sh else 8)
            (healed if http_ok(url) else problems).append("dashboard: not answering, restarted"
                                                          + ("" if http_ok(url) else " but still down"))

    data = Path(root) / "data"
    du = shutil.disk_usage(data if data.exists() else Path(root))
    used = 100 * du.used / du.total
    if used > h.get("disk_prune_pct", 85):
        n = 0
        cutoff = time.time() - 30 * 86_400
        for d in (data / "charts", data / "logs"):
            for f in d.glob("*") if d.exists() else []:
                if f.is_file() and f.stat().st_mtime < cutoff:
                    f.unlink()
                    n += 1
        healed.append(f"disk {used:.0f}% full: pruned {n} old chart/log files")
        du = shutil.disk_usage(data if data.exists() else Path(root))
        used = 100 * du.used / du.total
    if used > h.get("disk_alert_pct", 90):
        problems.append(f"disk {used:.0f}% full")
    try:
        mem = {l.split(":")[0]: int(l.split()[1]) for l in Path("/proc/meminfo").read_text().splitlines()}
        avail_mb = mem.get("MemAvailable", 0) / 1024
        if avail_mb < h.get("min_free_mb", 80):
            problems.append(f"low memory: {avail_mb:.0f} MB free")
    except (OSError, ValueError, IndexError):
        avail_mb = None
    if ai_spend and ai_spend.get("cap"):
        share = ai_spend.get("spent", 0) / ai_spend["cap"]
        if share >= 0.9:
            problems.append(f"AI budget {share:.0%} spent (${ai_spend['spent']:.2f} of ${ai_spend['cap']:.0f}); "
                            "AI accounts fall back to the rules plan at the cap")
    for x in healed:
        changelog.log(root, "heal", x)
    status = {"checked": now_ms, "healed": healed, "problems": problems, "disk_used_pct": round(used, 1),
              "mem_free_mb": None if avail_mb is None else round(avail_mb)}
    _write(root, "server", status)
    return status
