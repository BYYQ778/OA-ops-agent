"""Run an isolated, in-process ASGI benchmark. No model, SSH or production traffic."""
from __future__ import annotations

import asyncio
import logging
import os
import statistics
import sys
import tempfile
import time
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
ROUTES = ("/", "/api/health", "/api/inspect/history", "/api/kb/conversations")
ASSETS = ("style.css", "vendor/chart.umd.min.js", "dashboard.js", "workspace.js")


async def measure(app, db):
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1") as client:
        print("route bytes p50_ms p95_ms")
        for route in ROUTES:
            times = []
            for _ in range(61):
                start = time.perf_counter()
                response = await client.get(route)
                response.raise_for_status()
                times.append(1000 * (time.perf_counter() - start))
            sample = times[1:]
            size = len(response.content)
            print(route, size, round(statistics.median(sample), 3), round(sorted(sample)[56], 3))
            if route == "/":
                print("initial_local_bytes", size + sum((ROOT / "ui/static" / f).stat().st_size for f in ASSETS))

        for chat_id in [db.create_conversation() for _ in range(30)]:
            for _ in range(5):
                db.save_message(chat_id, "user", "x" * 2000)
        response = await client.get("/api/kb/conversations")
        response.raise_for_status()
        assert len(response.json()["conversations"]) == 30
        print("list_bytes", len(response.content))


def main():
    sys.path.insert(0, str(ROOT))
    with tempfile.TemporaryDirectory() as data:
        os.environ.update(OA_DATA_DIR=data, OA_ENABLE_BACKGROUND_STARTUP="0", OA_AUTH_BYPASS_LOOPBACK="1",
                          HF_HUB_OFFLINE="1", OA_LLM_API_KEY="")
        from ui.server import create_app, db
        logging.disable(logging.CRITICAL)
        try:
            asyncio.run(measure(create_app(False), db))
        finally:
            db.close_all()
            logging.shutdown()


if __name__ == "__main__":
    main()
