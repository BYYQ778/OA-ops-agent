"""Exercise a real local inspection, SSE, concurrency and RCA in a disposable process.

No SSH, external model, SMTP, or operator database is required. Findings are never printed.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import sys
import tempfile
import time
from pathlib import Path

import httpx
import uvicorn


async def verify(client: httpx.AsyncClient, db) -> None:
    url = "/api/v1/incidents/analyze"
    latest = {"use_latest_inspection": True}
    assert (await client.post(url, json=latest)).status_code == 409
    start = time.perf_counter()
    async with client.stream("GET", "/api/dashboard/stream") as stream:
        stream.raise_for_status()
        assert "text/event-stream" in stream.headers["content-type"]
        requests = [client.post("/api/inspect/run") for _ in range(2)]
        requests.extend(client.get("/api/health") for _ in range(12))
        results = await asyncio.gather(*requests)
        assert sorted(r.status_code for r in results[:2]) == [200, 409]
        assert all(r.status_code == 200 for r in results[2:])
        assert len({r.headers["x-request-id"] for r in results}) == len(results)
        line = await asyncio.wait_for(anext(stream.aiter_lines()), timeout=10)
        assert line.startswith("data: ")
        event = json.loads(line[6:])
        assert event["mode"] == "local"
        assert event == (await client.get("/api/dashboard/metrics")).json()
        assert event["summary"]["total_checks"] == 6
        rows = db.latest_real_batch()
        assert len(rows) == 6 and not any(row["is_simulated"] for row in rows)
        stored = {row["check_type"]: row["status"] for row in rows}
        assert stored == {item["type"]: item["status"] for item in event["checks"]}
        print("inspection=200 duplicate=409 health=12/12 request_ids=14/14")
        print("local_records=6 sse_matches_database=true elapsed_seconds=", round(time.perf_counter() - start, 2))
    result = await client.post(url, json=latest)
    result.raise_for_status()
    body = result.json()
    report = body["report"]
    assert body["saved"] and report["read_only"]
    detail = await client.get("/api/v1/incidents/" + report["incident_id"])
    detail.raise_for_status()
    assert detail.json()["report"] == report
    print("report_round_trip=true")


async def run():
    from ui.server import app_config, create_app, dashboard_manager, db

    app_config.set("inspection.mode", "local")
    app_config.set("inspection.ssh_hosts", [])
    app_config.set("llm.provider", "deepseek")
    app_config.set("llm.api_key", "")  # Explicit no-key branch selects the deterministic report.
    logging.disable(logging.INFO)
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        base_url = f"http://127.0.0.1:{sock.getsockname()[1]}"
        settings = uvicorn.Config(create_app(False), log_config=None, access_log=False, proxy_headers=False,
                                  timeout_graceful_shutdown=4)
        server = uvicorn.Server(settings)
        task = asyncio.create_task(server.serve(sockets=[sock]))
        try:
            for _ in range(200):
                if server.started or task.done():
                    break
                await asyncio.sleep(.05)
            assert server.started
            async with httpx.AsyncClient(base_url=base_url, timeout=60, trust_env=False) as client:
                await verify(client, db)
                for _ in range(40):
                    if not dashboard_manager._subscribers:
                        break
                    await asyncio.sleep(.05)
                assert not dashboard_manager._subscribers
                print("sse_subscribers_after_close=0")
        finally:
            server.should_exit = True
            await task
            db.close_all()


if __name__ == "__main__":
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    with tempfile.TemporaryDirectory() as data:
        os.environ.update(OA_DATA_DIR=data, OA_CONFIG_READONLY="1", OA_ENABLE_BACKGROUND_STARTUP="0",
                          OA_AUTH_ENABLED="1", OA_AUTH_BYPASS_LOOPBACK="1", OA_LLM_API_KEY="",
                          OA_TRACING="0", HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1")
        try:
            asyncio.run(run())
        finally:
            logging.disable(logging.CRITICAL)
            logging.shutdown()
