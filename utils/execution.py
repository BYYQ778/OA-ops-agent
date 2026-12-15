"""Bounded execution of registered diagnostics. Never accept shell text or model-selected callables."""
from __future__ import annotations

import concurrent.futures
import contextvars
import threading
import time
from contextlib import contextmanager

from fastapi import HTTPException

from utils.logger import get_logger
from utils.metrics import metrics
from utils.tracing import span

log = get_logger("oa.tools")
# Native client/subprocess timeouts remain necessary. The outer deadline bounds the HTTP wait.
READ_TOOLS = {
    "analyze_log_content": 15, "check_cert_expiry": 20, "batch_check_certs": 60,
    "ping_host": 20, "check_tcp_port": 12, "dns_resolve": 30, "traceroute_host": 40,
    "http_health_check": 30, "check_mysql_status": 90, "show_mysql_slow_queries": 35,
    "check_redis_status": 40, "check_mssql_status": 90, "check_oracle_status": 90,
    "audit_ssh_config": 20, "check_failed_logins": 20, "audit_firewall_rules": 45,
    "check_listening_ports": 20, "audit_cron_jobs": 30,
}
_pool = concurrent.futures.ThreadPoolExecutor(max_workers=8, thread_name_prefix="diagnostic")
_slots = threading.BoundedSemaphore(8)


@contextmanager
def measured(kind: str, name: str):
    start = time.perf_counter()
    status = "ok"
    try:
        with span(f"{kind}.{name}"):
            yield
    except BaseException:
        status = "failed"
        raise
    finally:
        elapsed = time.perf_counter() - start
        metrics.observe(f"oa_{kind}_duration_seconds", elapsed, {"name": name})
        metrics.inc_labeled(f"oa_{kind}_calls_total", {"name": name, "status": status})
        log.info("kind=%s name=%s status=%s duration_ms=%.1f", kind, name, status, elapsed * 1000)


def observe_usage(response):
    """Only record counts explicitly returned by the model provider."""
    usage = getattr(response, "usage_metadata", None)
    if not isinstance(usage, dict):
        return
    for key in ("input_tokens", "output_tokens"):
        value = usage.get(key)
        if isinstance(value, int) and value >= 0:
            metrics.inc_labeled("oa_model_tokens_total", {"kind": key}, value)


def invoke_read(name, tool, payload):
    """Private adapter for typed, RBAC-protected endpoints. LangChain validates its input schema."""
    timeout = READ_TOOLS.get(name)
    if timeout is None or getattr(tool, "name", name) != name:
        raise HTTPException(403, "工具未注册")
    if not _slots.acquire(blocking=False):
        raise HTTPException(429, "诊断任务已满，请稍后重试")
    try:
        job = _pool.submit(contextvars.copy_context().run, tool.invoke, payload)
    except BaseException:
        _slots.release()
        raise
    job.add_done_callback(lambda _: _slots.release())
    with measured("tool", name):
        try:
            result = job.result(timeout=timeout)
        except TimeoutError:
            job.cancel()
            raise HTTPException(504, "诊断超时，请检查目标状态") from None
        except Exception as exc:
            log.warning("tool=%s error=%s", name, type(exc).__name__)
            raise HTTPException(502, "诊断失败，请检查参数及目标可用性") from None
        if not isinstance(result, str) or not result.strip():
            raise HTTPException(502, "工具没有返回有效结果")
        return result
