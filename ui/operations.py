"""Explicit, bounded approval for destructive knowledge-base operations."""
from __future__ import annotations

import hashlib
import secrets
import threading
import time
from collections import OrderedDict
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import APIRouter, Form, HTTPException, Request

from utils.config import config
from utils.logger import get_logger
from utils.security import SESSION_COOKIE_NAME

router = APIRouter()
audit = get_logger("oa.operations")


@dataclass(frozen=True)
class Operation:
    name: str
    level: str
    effect: str


CHANGES = {
    "/api/kb/delete": Operation("delete_document", "L2", "删除文档及其索引"),
    "/api/kb/clear": Operation("clear_knowledge", "L3", "清空全部文档和知识图谱，无法撤销"),
}
TTL_SECONDS = 120
_pending: OrderedDict[str, tuple[float, tuple[str, ...]]] = OrderedDict()
_lock = threading.Lock()
# This process must not treat a previous batch as evidence for a failed or running inspection.
latest_inspection_blocked = threading.Event()


def owner(request: Request) -> str:
    user = getattr(request.state, "oa_user", None)
    if user is None:
        return ""
    return hashlib.sha256(user["username"].encode()).hexdigest()


async def check_diagnostic_scope(request: Request) -> None:
    """A viewer can only select a target explicitly listed by the operator."""
    path = request.url.path
    user = getattr(request.state, "oa_user", {})
    if user.get("role") != "viewer" or request.method != "POST":
        return
    if not path.startswith(("/api/net/", "/api/db/", "/api/ssl/")):
        return
    fields = await request.form()
    field = {"/api/net/http": "url", "/api/ssl/batch": "domains", "/api/ssl/check": "domain",
             "/api/net/dns": "domain", "/api/net/port": "host_port"}.get(path, "host")
    raw = str(fields.get(field, ""))
    allowed = {str(x).lower() for x in config.get("security.viewer_targets", [])}
    try:
        targets = list(filter(None, (s.strip() for s in raw.splitlines())))
        if field != "domains" and len(targets) != 1:
            raise ValueError
        for target in targets:
            if field != "url" and any(c in target for c in "/@?#\\"):
                raise ValueError
            address = urlsplit(target if "://" in target else "//" + target)
            if not address.hostname or address.hostname.lower() not in allowed:
                raise ValueError
        if not targets:
            raise ValueError
    except ValueError:
        raise HTTPException(403, "目标不在只读账户授权范围内") from None


def conversation_key(request: Request, public_id: str) -> str:
    if not public_id.strip() or len(public_id) > 128 or any(ord(c) < 32 for c in public_id):
        raise HTTPException(422, "无效的对话编号")
    scope = owner(request)
    if scope:
        return f"@{scope}:{public_id}"
    if public_id.startswith("@"):
        raise HTTPException(422, "保留的对话编号")
    return public_id


def _binding(request: Request, path: str, target: str) -> tuple[str, ...]:
    token = request.cookies.get(SESSION_COOKIE_NAME, "")
    return (owner(request), hashlib.sha256(token.encode()).hexdigest(), path, target)


@router.post("/api/operations/preview")
def preview(request: Request, path: str = Form(...), target: str = Form("", max_length=255)):
    """Dry run. No mutation or model access. Confirmation must be a separate request."""
    op = CHANGES.get(path)
    if not op or bool(target.strip()) != (path == "/api/kb/delete"):
        raise HTTPException(422, "未知操作或目标无效")
    nonce = secrets.token_urlsafe(32)
    with _lock:
        while len(_pending) >= 512:
            _pending.popitem(last=False)
        _pending[nonce] = (time.monotonic() + TTL_SECONDS, _binding(request, path, target))
    audit.info("preview operation=%s risk=%s actor=%s", op.name, op.level, owner(request)[:12] or "local")
    return {"level": op.level, "effect": op.effect, "target": target, "approval": nonce, "expires_in": TTL_SECONDS}


def require_confirmation(request: Request, target: str = "") -> None:
    path = request.url.path
    with _lock:
        item = _pending.pop(request.headers.get("X-OA-Approval", ""), None)
    approved = bool(item and item[0] > time.monotonic() and item[1] == _binding(request, path, target))
    op = CHANGES[path]
    audit.info("approval operation=%s risk=%s actor=%s approved=%s", op.name, op.level,
               owner(request)[:12] or "local", approved)
    if not approved:
        raise HTTPException(409, "请先预览并确认本次操作，确认仅在两分钟内有效")
