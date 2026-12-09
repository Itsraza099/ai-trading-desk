"""Build the static demo (GitHub Pages): the dashboard on seeded fake data, no server.

Seeds the demo data, asks the real API for every answer the app can request, saves each as JSON next to a static
build of the frontend. Output: site/ (git-ignored; the Pages workflow builds it).

    uv run python scripts/build_static_demo.py          # needs Node for the frontend build
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

from starlette.testclient import TestClient

from crypto_desk.config import load_config
from crypto_desk.dashboard.demo import seed
from crypto_desk.dashboard.server import create_app

ROOT = Path(__file__).resolve().parents[1]
WEB = ROOT / "src/crypto_desk/dashboard/web"
SITE = ROOT / "site"


def key(path: str) -> str:   # must match staticKey() in web/src/lib/api.ts
    return re.sub(r"[^A-Za-z0-9]+", "_", re.sub(r"^/api/", "", path))


def main() -> None:
    env = dict(os.environ, VITE_STATIC="1")
    subprocess.run(["npm", "run", "build"], cwd=WEB, env=env, check=True)
    css = next((SITE / "assets").glob("*.css"))   # fonts: absolute server path -> relative to the css file
    css.write_text(css.read_text().replace("/static/vendor/fonts/", "../fonts/"))
    shutil.copytree(ROOT / "src/crypto_desk/dashboard/static/vendor/fonts", SITE / "fonts", dirs_exist_ok=True)

    cfg = load_config(ROOT / "config/config.yaml")
    data_dir = seed(Path(tempfile.mkdtemp(prefix="crypto-desk-static-")), int(time.time() * 1000))
    client = TestClient(create_app(data_dir, cfg.raw, demo=True))
    out = SITE / "demo-data"
    out.mkdir(parents=True, exist_ok=True)
    charts: set[str] = set()

    def grab(path: str):
        r = client.get(path)
        if r.status_code != 200:
            print("skip", path, r.status_code)
            return None
        (out / f"{key(path)}.json").write_text(r.text)
        charts.update(re.findall(r'"chart":\s*"([^"]+\.png)"', r.text))
        return r.json()

    ov = grab("/api/overview") or {}
    for p in ["agents", "markets", "now", "scorecard", "shadow", "filters", "learning",
              "trades", "trades?limit=300", "decisions?limit=80"]:
        grab(f"/api/{p}")
    for period in ["1d", "1w", "1m", "all"]:
        grab(f"/api/analytics?period={period}")
    coins = ov.get("coins") or ["BTC", "ETH", "SOL", "BNB", "DOGE"]
    for coin in coins:
        for tf in ["15m", "1h", "4h", "1d"]:
            grab(f"/api/chart?coin={coin}&tf={tf}")
    trades = json.loads((out / f"{key('/api/trades?limit=300')}.json").read_text())
    for t in trades if isinstance(trades, list) else []:
        d = grab(f"/api/trade/{t['id']}")
        if d and d.get("window"):
            grab(f"/api/candles?coin={d['coin']}&tf=15m&since={d['window'][0]}&until={d['window'][1]}")
    (SITE / "charts").mkdir(exist_ok=True)
    for name in charts:
        r = client.get(f"/charts/{name}")
        if r.status_code == 200:
            (SITE / "charts" / name).write_bytes(r.content)
    (SITE / ".nojekyll").write_text("")
    print(f"site/: {len(list(out.iterdir()))} API answers, {len(charts)} chart images")


if __name__ == "__main__":
    main()
