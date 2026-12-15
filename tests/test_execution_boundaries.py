"""Failure and isolation contracts. No network and no live knowledge-base mutation."""
from __future__ import annotations

import threading
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from fastapi import HTTPException, Request

from ui import operations
from utils import execution, host_metrics


def _request(*, actor="ops", token="session-a", approval="") -> Request:
    return Request({
        "type": "http", "path": "/api/kb/clear", "method": "POST",
        "headers": [(b"cookie", f"oa_session={token}".encode()), (b"x-oa-approval", approval.encode())],
        "state": {"oa_user": {"username": actor, "role": "admin"}},
    })


@pytest.mark.parametrize("actor,token,age", [
    ("ops", "session-a", 120),
    ("ops", "session-b", 1),
    ("other", "session-a", 1),
])
def test_clear_confirmation_expiry_and_identity(monkeypatch, actor, token, age):
    now = 100.0
    monkeypatch.setattr(operations, "time", SimpleNamespace(monotonic=lambda: now))
    receipt = operations.preview(_request(), "/api/kb/clear", "")
    assert receipt["expires_in"] == 120 and receipt["level"] == "L3"
    now += age
    key = receipt["approval"]
    with pytest.raises(HTTPException) as rejected:
        operations.require_confirmation(_request(actor=actor, token=token, approval=key))
    assert rejected.value.status_code == 409
    with pytest.raises(HTTPException):
        operations.require_confirmation(_request(approval=key))


def test_confirmation_is_consumed_by_at_most_one_worker():
    key = operations.preview(_request(), "/api/kb/clear", "")["approval"]
    start = threading.Barrier(2, timeout=4)

    def consume():
        start.wait()
        try:
            operations.require_confirmation(_request(approval=key))
            return 200
        except HTTPException as exc:
            return exc.status_code

    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=2) as workers:
        futures = [workers.submit(consume) for _ in range(2)]
        assert sorted(f.result(timeout=5) for f in futures) == [200, 409]


def test_registry_rejects_unknown_or_mismatched_tool_without_invoking():
    invoke = Mock()
    for name in ("unregistered", "ping_host"):
        with pytest.raises(HTTPException) as denied:
            execution.invoke_read(name, SimpleNamespace(name="dns_resolve", invoke=invoke), {})
        assert denied.value.status_code == 403
    invoke.assert_not_called()


@pytest.mark.parametrize("value", [None, "  ", {}, RuntimeError("sensitive details")])
def test_failed_or_empty_tool_result_is_not_success(value):
    def invoke(_):
        if isinstance(value, Exception):
            raise value
        return value

    with pytest.raises(HTTPException) as failed:
        execution.invoke_read("ping_host", SimpleNamespace(name="ping_host", invoke=invoke), {})
    assert failed.value.status_code == 502 and "sensitive" not in str(failed.value.detail)


def test_timed_out_worker_keeps_its_slot_until_it_finishes(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    started = threading.Event()
    release = threading.Event()
    slots = threading.BoundedSemaphore(1)
    monkeypatch.setattr(execution, "_slots", slots)
    monkeypatch.setitem(execution.READ_TOOLS, "ping_host", .25)

    def blocked(_):
        started.set()
        release.wait(timeout=5)
        return "finished"

    with ThreadPoolExecutor(max_workers=1) as pool:
        monkeypatch.setattr(execution, "_pool", pool)
        tool = SimpleNamespace(name="ping_host", invoke=blocked)
        try:
            with pytest.raises(HTTPException) as timeout:
                execution.invoke_read("ping_host", tool, {})
            assert timeout.value.status_code == 504 and started.is_set()
            with pytest.raises(HTTPException) as busy:
                execution.invoke_read("ping_host", tool, {})
            assert busy.value.status_code == 429
        finally:
            release.set()
    assert slots.acquire(blocking=False)
    slots.release()


def test_linux_procfs_parsing_in_isolated_files(tmp_path, monkeypatch):
    """Check parsing on all CI platforms without requiring a Linux VM."""
    def proc(filename):
        return tmp_path / Path(filename).relative_to("/proc")

    monkeypatch.setattr(host_metrics, "Path", proc)
    monkeypatch.setattr(host_metrics, "os", SimpleNamespace(name="posix"))
    (tmp_path / "net").mkdir()
    (tmp_path / "net/tcp").write_text("header\n0: 00000000:1F90 peer 0A\n1: 00000000:01BB peer 01\n")
    (tmp_path / "stat").write_text("cpu  10 0 20 50 5 1 2 3 0 0\n")
    (tmp_path / "meminfo").write_text("MemTotal: 4096 kB\nMemAvailable: 3072 kB\n")
    (tmp_path / "42").mkdir()
    (tmp_path / "42/comm").write_text("java\n")
    assert host_metrics.linux_listeners() == {8080}
    assert host_metrics.cpu_times() == (55, 91)
    assert host_metrics.memory_bytes() == (4096 * 1024, 3072 * 1024)
    assert host_metrics.linux_process_count("java") == 1
    assert host_metrics.linux_process_count("nginx") == 0
