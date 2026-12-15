"""Low-risk system endpoints shared by the source and packaged applications."""

from collections.abc import Callable
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException

from utils.database import db


def create_system_router(
    base_dir: Path,
    get_kb_status: Callable[[], dict[str, Any]],
) -> APIRouter:
    router = APIRouter()

    @router.get("/api/health")
    async def health() -> dict[str, Any]:
        kb_status = get_kb_status()
        return {
            "status": "ok",
            "version": "3.0.1",
            "kb_state": kb_status.get("state", "loading"),
            "kb_error": kb_status.get("error"),
        }

    @router.get("/api/ready")
    def ready() -> dict[str, str]:
        if not db.is_ready():
            raise HTTPException(503, "数据库不可用")
        return {"status": "ready", "kb_state": str(get_kb_status().get("state", "loading"))}

    @router.get("/api/dev/version")
    def dev_version() -> dict[str, float | str]:
        latest = 0.0
        for subdirectory in ("templates", "static"):
            root = base_dir / subdirectory
            if not root.is_dir():
                continue
            for path in root.rglob("*"):
                if not path.is_file():
                    continue
                try:
                    latest = max(latest, path.stat().st_mtime)
                except OSError:
                    pass
        return {"version": f"{latest:.3f}", "ts": latest}

    return router
