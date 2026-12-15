"""第 5 周 w5-6：RBAC 认证门（回环旁路/远端 401/登录放行/角色 403/豁免/跳转）。"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi import APIRouter, FastAPI
from fastapi.testclient import TestClient

from ui.routers.auth import create_auth_router
from ui.server import create_app
from utils.security import AuthUser, LoginRateLimiter

pytestmark = pytest.mark.allow_hosts(["127.0.0.1", "::1", "localhost"])

_ADMIN_PW = "admin-pass-1"
_VIEWER_PW = "viewer-pass-1"


class _Config:
    """最小 config 替身（点号路径 get）。"""

    def __init__(self, data: dict[str, Any]) -> None:
        self._data = data

    def get(self, path: str, default: Any = None) -> Any:
        value: Any = self._data
        for key in path.split("."):
            if not isinstance(value, dict):
                return default
            value = value.get(key)
            if value is None:
                return default
        return value


def _fake_app() -> FastAPI:
    """真实 create_app（门用真实 config：enabled=True/bypass_loopback=True）+ 注入假用户。"""
    users = [
        AuthUser(username="admin", password=_ADMIN_PW, role="admin"),
        AuthUser(username="viewer", password=_VIEWER_PW, role="viewer"),
    ]
    cfg = _Config({"auth": {"enabled": True, "bypass_loopback": True}})

    def factory() -> APIRouter:
        return create_auth_router(
            users_provider=lambda: users,
            limiter=LoginRateLimiter(max_attempts=50, window_seconds=60),
            get_config=lambda: cfg,
        )

    return create_app(enable_background_services=False, kb_agent_factory=lambda: None, auth_router_factory=factory)


def _remote(app: FastAPI) -> TestClient:
    return TestClient(app, client=("10.0.0.9", 5000))


def _login(client: TestClient, username: str, password: str) -> None:
    response = client.post("/api/auth/login", json={"username": username, "password": password})
    assert response.status_code == 200, response.text


def test_loopback_bypass_passthrough() -> None:
    client = TestClient(_fake_app())  # 默认主机 "testclient" 视同回环
    assert client.get("/api/v1/incidents").status_code == 200
    assert client.get("/api/auth/session").json()["mode"] == "loopback"


def test_invalid_cookie_does_not_fall_back_to_local_admin() -> None:
    client = TestClient(_fake_app())
    client.cookies.set("oa_session", "expired")
    assert client.get("/api/v1/incidents").status_code == 401
    assert client.get("/api/auth/session").json()["mode"] == "anonymous"


def test_public_origin_behind_proxy(monkeypatch) -> None:
    monkeypatch.setenv("OA_PUBLIC_ORIGIN", "https://ops.example.com/")
    client = _remote(_fake_app())
    path = "/api/auth/logout"
    assert client.post(path, headers={"Origin": "https://ops.example.com"}).status_code == 200
    assert client.post(path, headers={"Origin": "https://other.example.com"}).status_code == 403


def test_remote_anonymous_gets_401_with_request_id() -> None:
    client = _remote(_fake_app())
    response = client.get("/api/v1/incidents")
    assert response.status_code == 401
    assert response.json()["detail"] == "需要登录"
    assert response.headers.get("x-request-id")  # 中间件顺序证明：上下文在最外层


def test_remote_login_then_access() -> None:
    client = _remote(_fake_app())
    _login(client, "viewer", _VIEWER_PW)
    assert client.get("/api/v1/incidents").status_code == 200


def test_remote_viewer_forbidden_on_admin_route() -> None:
    client = _remote(_fake_app())
    _login(client, "viewer", _VIEWER_PW)
    response = client.post("/api/inspect/stop")
    assert response.status_code == 403
    assert "权限不足" in response.json()["detail"]


def test_remote_admin_allowed_on_admin_route() -> None:
    client = _remote(_fake_app())
    _login(client, "admin", _ADMIN_PW)
    response = client.post("/api/inspect/stop")
    assert response.status_code == 200  # 调度器未运行 → ok False，但门已放行
    assert response.json()["ok"] is False


def test_remote_viewer_can_use_query_whitelist() -> None:
    client = _remote(_fake_app())
    _login(client, "viewer", _VIEWER_PW)
    response = client.post("/api/v1/rag/query", json={"question": "x"})
    assert response.status_code == 200  # kb 未注入 → available False，但非 401/403


def test_remote_viewer_forbidden_on_conversation_management() -> None:
    client = _remote(_fake_app())
    _login(client, "viewer", _VIEWER_PW)

    delete = client.post("/api/kb/conversation/delete", data={"conversation_id": "c1"})
    rename = client.post("/api/kb/conversation/rename", data={"conversation_id": "c1", "title": "x"})

    assert delete.status_code == 403
    assert rename.status_code == 403
    assert "权限不足" in delete.json()["detail"]


def test_remote_admin_allowed_on_conversation_management() -> None:
    client = _remote(_fake_app())
    _login(client, "admin", _ADMIN_PW)

    delete = client.post("/api/kb/conversation/delete", data={"conversation_id": "missing"})
    rename = client.post("/api/kb/conversation/rename", data={"conversation_id": "missing", "title": "x"})

    assert delete.status_code == 200  # 门已放行；会话不存在 → ok=False
    assert delete.json()["ok"] is False
    assert rename.status_code == 200
    assert rename.json()["ok"] is False


def test_public_paths_reachable_anonymously() -> None:
    client = _remote(_fake_app())
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/auth/session").status_code == 200
    assert client.get("/api/dev/version").status_code == 200
    assert client.get("/docs").status_code == 200
    assert client.get("/static/nonexistent.css").status_code == 404  # 豁免：404 而非 401


def test_page_redirect_to_login() -> None:
    client = _remote(_fake_app())
    response = client.get("/", follow_redirects=False)
    assert response.status_code == 302
    assert response.headers["location"] == "/login?next=%2F"


def test_bad_cookie_rejected() -> None:
    client = _remote(_fake_app())
    client.cookies.set("oa_session", "garbage-token")
    assert client.get("/api/v1/incidents").status_code == 401


def test_auth_disabled_gate_off(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ui.middleware.auth_enabled", lambda cfg: False)
    client = _remote(_fake_app())
    assert client.get("/api/v1/incidents").status_code == 200


def test_bypass_loopback_disabled_strict_mode(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("ui.middleware.bypass_loopback", lambda cfg: False)
    client = TestClient(_fake_app())  # 主机为 testclient，但严格模式下不再直通
    assert client.get("/api/v1/incidents").status_code == 401


def test_login_page_renders_anonymously() -> None:
    client = _remote(_fake_app())
    response = client.get("/login")
    assert response.status_code == 200
    assert "login-form" in response.text
    assert "OA运维Agent" in response.text

def test_scoped_chats_reports_and_cross_site_rejection() -> None:
    app = _fake_app()
    first = _remote(app)
    second = _remote(app)
    _login(first, "viewer", _VIEWER_PW)
    _login(second, "admin", _ADMIN_PW)
    cid = first.post("/api/kb/conversation").json()["conversation_id"]
    assert cid in {r["id"] for r in first.get("/api/kb/conversations").json()["conversations"]}
    assert cid not in {r["id"] for r in second.get("/api/kb/conversations").json()["conversations"]}
    assert not second.post("/api/kb/conversation/delete", data={"conversation_id": cid}).json()["ok"]
    report = first.post("/api/v1/incidents/analyze", json={}).json()["report"]
    url = "/api/v1/incidents/" + report["incident_id"]
    assert first.get(url).status_code == 200
    assert second.get(url).status_code == 404
    assert TestClient(app).post("/api/inspect/stop", headers={"Origin": "https://external.invalid"}).status_code == 403
    assert first.post("/api/operations/preview", data={"path": "/api/kb/clear"}).status_code == 403
    denied = first.post("/api/db/mysql", data={"host": "unlisted.invalid", "url": "https://localhost"})
    assert denied.status_code == 403
