"""
OA运维助手 — FastAPI Web 服务端
================================
纯 HTML/CSS/JS 前端 + FastAPI 后端。
所有 agent 模块代码完全不动，通过 API 端点调用。
"""

import os
import sys
import json
import re
import yaml
import tempfile
import uuid
from urllib.parse import urlsplit
from pathlib import Path
from typing import Any, Callable, Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from fastapi.exceptions import RequestValidationError
from fastapi import Depends, Query, HTTPException, APIRouter, FastAPI, Request, Form, UploadFile, File
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
import uvicorn

from agents.inspection_agent import UNSAVED_REPORT, InspectionAgent, run_unified_inspection
from agents.log_analysis_agent import LogAnalysisAgent, analyze_log_content
from agents.ssl_monitor import check_cert_expiry, batch_check_certs
from agents.network_diag import ping_host, check_tcp_port, dns_resolve, traceroute_host, http_health_check
from agents.db_inspector import check_mysql_status, check_redis_status, show_mysql_slow_queries, check_mssql_status, check_oracle_status
from agents.security_audit import audit_ssh_config, check_failed_logins, audit_firewall_rules, check_listening_ports, audit_cron_jobs
from utils.logger import get_logger
from utils.execution import invoke_read
from utils.config import atomic_text, config as app_config, data_override
from utils.database import db
from utils.scheduler import InspectionScheduler
from utils.dashboard import dashboard_manager
from utils.metrics import init_default_metrics
from utils.security import SecurityGateError, enforce_startup_security
from utils.tracing import configure_tracing
from ui.operations import (
    check_diagnostic_scope, conversation_key, latest_inspection_blocked, owner, require_confirmation,
    router as operations_router,
)
from ui.routers.auth import create_auth_router
from ui.routers.incidents import create_incidents_router
from ui.routers.system import create_system_router
from ui.middleware import AuthGateMiddleware, MetricsMiddleware, RequestContextMiddleware

logger = get_logger(__name__)

# ---- FastAPI App ----
from contextlib import asynccontextmanager, contextmanager
from starlette.concurrency import run_in_threadpool


def _ensure_ollama_running() -> bool:
    """provider=ollama 时检测本地 Ollama，未运行则自动拉起（与 scripts/启动.bat 第3步一致）。

    返回是否就绪；任何失败只告警不抛出（无 Ollama 的机器优雅降级，
    问答走既有 Connection error 回退逻辑）。
    """
    import time
    import shutil as _shutil
    import subprocess as _subprocess
    import urllib.request as _urlreq

    base = app_config.get("llm.ollama.base_url", "http://localhost:11434/v1")
    version_url = base.rstrip("/").removesuffix("/v1") + "/api/version"
    # 强制绕过系统代理（历史坑：代理会干扰 localhost 探测）
    _opener = _urlreq.build_opener(_urlreq.ProxyHandler({}))

    def _reachable() -> bool:
        try:
            with _opener.open(version_url, timeout=2) as r:
                return r.status == 200
        except Exception:  # noqa: BLE001
            return False

    if _reachable():
        logger.info("Ollama 服务已在运行 (%s)", base)
        return True

    exe = _shutil.which("ollama")
    if exe is None:
        for _p in (
            r"E:\Ollama\ollama.exe",
            os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"),
            r"C:\Program Files\Ollama\ollama.exe",
        ):
            if os.path.isfile(_p):
                exe = _p
                break
    if exe is None:
        logger.warning(
            "provider=ollama 但 Ollama 未运行且找不到 ollama.exe（11434 无响应），"
            "本地 LLM 不可用；如需使用请安装并启动 Ollama"
        )
        return False

    logger.info("Ollama 未运行，自动启动: %s serve", exe)
    try:
        flags = 0
        if sys.platform == "win32":
            flags = _subprocess.DETACHED_PROCESS | _subprocess.CREATE_NO_WINDOW
        _subprocess.Popen(
            [exe, "serve"],
            stdout=_subprocess.DEVNULL,
            stderr=_subprocess.DEVNULL,
            creationflags=flags,
            close_fds=True,
        )
    except Exception as e:  # noqa: BLE001
        logger.warning("Ollama 自动启动失败: %s", e)
        return False

    for _ in range(40):  # 最多等 20 秒
        time.sleep(0.5)
        if _reachable():
            logger.info("Ollama 已就绪（自动启动成功）")
            return True
    logger.warning("Ollama 启动超时（20s），如持续失败请手动运行 ollama serve")
    return False


@asynccontextmanager
async def _lifespan(app: FastAPI):
    """服务启动时：后台拉起 Ollama（如配置）+ 预热知识库引擎（均不阻塞启动）。"""
    if not app.state.enable_background_services:
        yield
        return
    if app_config.get("llm.provider", "ollama") == "ollama":
        _threading.Thread(target=_ensure_ollama_running, daemon=True, name="ollama-ensure").start()
    _prewarm_kb()
    try:
        yield
    finally:
        scheduler.shutdown()


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
legacy_router = APIRouter(dependencies=[Depends(check_diagnostic_scope)])


def create_app(
    enable_background_services: bool | None = None,
    kb_agent_factory: Optional[Callable[[], Any]] | None = None,
    auth_router_factory: Optional[Callable[[], APIRouter]] | None = None,
) -> FastAPI:
    """Create an application while allowing tests/demo mode to disable model startup.

    kb_agent_factory: 供 /api/v1 根因诊断取知识库检索器；None 时默认使用全局 get_kb_agent。
    auth_router_factory: 供测试注入认证依赖（假用户/限速器）；None 时按默认配置构建。
    """
    if enable_background_services is None:
        enable_background_services = os.environ.get("OA_ENABLE_BACKGROUND_STARTUP", "1") != "0"
    application = FastAPI(title="OA 智能运维 Agent", version="3.0.1", lifespan=_lifespan)
    application.state.enable_background_services = enable_background_services

    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Never echo the submitted body, which may contain passwords or log excerpts.
        fields = [str(e["loc"][-1]) for e in exc.errors()[:5] if e.get("loc")]
        return JSONResponse({"detail": "请检查输入格式和范围", "fields": fields}, status_code=422)

    # 注意：starlette 的 add_middleware 后加的更外层；顺序 = 请求上下文 → 指标 → 认证门 → 路由
    application.add_middleware(AuthGateMiddleware)
    application.add_middleware(MetricsMiddleware)
    application.add_middleware(RequestContextMiddleware)
    init_default_metrics("3.0.1")
    configure_tracing()

    application.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")
    application.include_router(create_system_router(Path(BASE_DIR), lambda: _kb_state))
    application.include_router(auth_router_factory() if auth_router_factory is not None else create_auth_router())
    application.include_router(create_incidents_router(kb_agent_factory or (lambda: get_kb_agent())))
    application.include_router(operations_router)
    application.include_router(legacy_router)
    return application


ASSET_VERSION = str(max(p.stat().st_mtime_ns for p in (Path(BASE_DIR) / "static").glob("*.*")))
templates = Jinja2Templates(directory=os.path.join(BASE_DIR, "templates"))

# ---- 全局状态 ----
scheduler = InspectionScheduler()

# ============ 页面路由 ============

@legacy_router.get("/", response_class=HTMLResponse)
async def index(request: Request):
    mode = app_config.get("inspection.mode", "simulated")
    mode_label = {"ssh": "SSH远程", "local": "本机", "auto": "SSH优先", "simulated": "模拟"}.get(mode, mode)
    sched_status = f"调度器: {'运行中' if scheduler.is_running else '已停止'} | 模式: {mode_label}"
    template = templates.get_template("index.html")
    html = template.render(
        version="3.0.1",
        cache_buster=ASSET_VERSION,
        inspection_mode=mode_label,
        scheduler_status=sched_status,
        is_running=scheduler.is_running,
    )
    return HTMLResponse(html)


@legacy_router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request):
    """登录页（第 5 周；认证门对远端未登录页面的跳转目标）。"""
    import time
    template = templates.get_template("login.html")
    html = template.render(version="3.0.1", cache_buster=str(int(time.time())))
    return HTMLResponse(html)



# ============ 巡检 API ============

def _inspect_with_dashboard():
    if not _inspection_lock.acquire(blocking=False):
        raise HTTPException(409, "已有巡检任务正在运行，请等待完成")
    try:
        return _execute_inspection()
    finally:
        _inspection_lock.release()


def _execute_inspection():
    """执行巡检并将结果推送到仪表盘（调度器回调 + 手动巡检共用）"""
    latest_inspection_blocked.set()
    result = run_unified_inspection()
    if result.startswith(UNSAVED_REPORT):
        raise HTTPException(503, UNSAVED_REPORT)
    if result.startswith(("[错误]", "SSH 巡检失败")) or "OA系统巡检报告（SSH 连接失败）" in result:
        raise HTTPException(503, result)
    latest_inspection_blocked.clear()
    dashboard_manager.push(result)
    return result


@legacy_router.post("/api/inspect/run")
def api_inspect():
    result = _inspect_with_dashboard()
    return {"result": result}


@legacy_router.post("/api/inspect/start")
def api_inspect_start(interval: int = Form(..., ge=5, le=86400)):
    ok = scheduler.start(task_func=_inspect_with_dashboard, interval=interval)
    return {"ok": ok, "msg": "已启动" if ok else "已在运行中"}

@legacy_router.post("/api/inspect/stop")
def api_inspect_stop():
    ok = scheduler.stop()
    mode = app_config.get("inspection.mode", "simulated")
    mode_label = {"ssh": "SSH远程", "local": "本机", "auto": "SSH优先", "simulated": "模拟"}.get(mode, mode)
    return {
        "ok": ok, "msg": "已停止" if ok else "未运行",
        "status": f"调度器: {'运行中' if scheduler.is_running else '已停止'} | 模式: {mode_label} | 间隔: {scheduler.interval}秒"
    }

@legacy_router.post("/api/inspect/adjust")
def api_inspect_adjust(interval: int = Form(..., ge=5, le=86400)):
    ok = scheduler.adjust_interval(interval)
    return {"ok": ok, "msg": f"间隔已调整: {interval}秒" if ok else "巡检未运行"}

@legacy_router.get("/api/inspect/status")
async def api_inspect_status():
    mode = app_config.get("inspection.mode", "simulated")
    mode_label = {"ssh": "SSH远程", "local": "本机", "auto": "SSH优先", "simulated": "模拟"}.get(mode, mode)
    return {
        "running": scheduler.is_running,
        "interval": scheduler.interval,
        "mode": mode_label,
        "status": f"调度器: {'运行中' if scheduler.is_running else '已停止'} | 模式: {mode_label} | 间隔: {scheduler.interval}秒"
    }

@legacy_router.get("/api/inspect/history")
def api_inspect_history(days: int = Query(7, ge=1, le=365)):
    try:
        summary = db.get_inspection_summary(days)
        records = db.get_inspection_history(days=days, limit=20)
        return {"summary": summary, "records": records}
    except Exception as e:
        logger.warning("巡检历史不可用 type=%s", type(e).__name__)
        raise HTTPException(503, "巡检历史暂时不可用") from None

@legacy_router.get("/api/db/overview")
def api_db_overview():
    try:
        stats = db.get_db_stats()
        stats.pop("db_path", None)
        return stats
    except Exception as e:
        logger.warning("统计不可用 type=%s", type(e).__name__)
        raise HTTPException(503, "数据库统计暂时不可用") from None


# ============ 日志分析 API ============

@legacy_router.post("/api/log/analyze")
def api_log_analyze(log_text: str = Form("", max_length=250000)):
    if not log_text.strip():
        return {"result": "请输入需要分析的日志内容"}
    result = invoke_read("analyze_log_content", analyze_log_content, {"log_text": log_text})
    return {"result": result}


@legacy_router.post("/api/log/ocr")
def api_log_ocr(file: UploadFile = File(...)):
    """上传截图 → OCR 识别 → 自动分析"""
    from utils.ocr import extract_text_from_bytes

    content = file.file.read(8 * 1024 * 1024 + 1)
    if len(content) > 8 * 1024 * 1024:
        raise HTTPException(413, "截图不能超过 8 MiB")
    try:
        ocr_text = extract_text_from_bytes(content)
    except Exception as e:
        logger.warning("OCR 识别失败 type=%s", type(e).__name__)
        raise HTTPException(422, "截图识别失败，请检查图片格式与 OCR 依赖") from None

    if not ocr_text.strip():
        return {"text": "", "result": "OCR 未能识别到文字，请确认图片清晰度并重试"}

    # 将识别结果送入日志分析
    analysis = invoke_read("analyze_log_content", analyze_log_content, {"log_text": ocr_text})
    return {"text": ocr_text, "result": analysis}


# ============ SSL 证书 API ============

@legacy_router.post("/api/ssl/check")
def api_ssl_check(domain: str = Form(...)):
    result = invoke_read("check_cert_expiry", check_cert_expiry, {"domain": domain})
    return {"result": result}

@legacy_router.post("/api/ssl/batch")
def api_ssl_batch(domains: str = Form(..., max_length=8192)):
    if len(domains.splitlines()) > 32:
        raise HTTPException(422, "单次最多检查 32 个域名")
    result = invoke_read("batch_check_certs", batch_check_certs, {"domains_text": domains})
    return {"result": result}


# ============ 网络诊断 API ============

@legacy_router.post("/api/net/ping")
def api_ping(host: str = Form(...)):
    return {"result": invoke_read("ping_host", ping_host, {"host": host})}

@legacy_router.post("/api/net/port")
def api_port(host_port: str = Form(...)):
    return {"result": invoke_read("check_tcp_port", check_tcp_port, {"host_port": host_port})}

@legacy_router.post("/api/net/dns")
def api_dns(domain: str = Form(...)):
    return {"result": invoke_read("dns_resolve", dns_resolve, {"domain": domain})}

@legacy_router.post("/api/net/trace")
def api_trace(host: str = Form(...)):
    return {"result": invoke_read("traceroute_host", traceroute_host, {"host": host})}

@legacy_router.post("/api/net/http")
def api_http(url: str = Form(...)):
    return {"result": invoke_read("http_health_check", http_health_check, {"url": url})}


# ============ 数据库 API ============

def _db_parameters(request: Request, host: str, port: int, **fields) -> str:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9.:-]{0,252}", host) or not 1 <= port <= 65535:
        raise HTTPException(422, "数据库主机或端口无效")
    for key in ("user", "service"):
        if key in fields and not re.fullmatch(r"[\w.$#@-]{1,128}", fields[key]):
            raise HTTPException(422, "数据库用户或服务名无效")
    password = fields.get("password", "")
    if len(password) > 512 or any(c in password for c in "\r\n\0"):
        raise HTTPException(422, "数据库密码格式无效")
    # Never reuse a server-side default credential for a caller-supplied target.
    if owner(request) or host not in {"127.0.0.1", "localhost"} or any(c.isspace() for c in password):
        return json.dumps({"host": host, "port": port, **fields, "explicit": True})
    return f"host={host} port={port} " + " ".join(f"{k}={v}" for k, v in fields.items())


@legacy_router.post("/api/db/mysql")
def api_mysql(request: Request, host: str = Form("127.0.0.1"), port: int = Form(3306),
                    user: str = Form("root"), password: str = Form("")):
    config_text = _db_parameters(request, host, port, user=user, password=password)
    return {"result": invoke_read("check_mysql_status", check_mysql_status, {"config_text": config_text})}

@legacy_router.post("/api/db/mysql/slow")
def api_mysql_slow(request: Request, host: str = Form("127.0.0.1"), port: int = Form(3306),
                         user: str = Form("root"), password: str = Form("")):
    config_text = _db_parameters(request, host, port, user=user, password=password, limit=20)
    return {"result": invoke_read("show_mysql_slow_queries", show_mysql_slow_queries, {"config_text": config_text})}

@legacy_router.post("/api/db/redis")
def api_redis(request: Request, host: str = Form("127.0.0.1"), port: int = Form(6379), password: str = Form("")):
    config_text = _db_parameters(request, host, port, password=password)
    return {"result": invoke_read("check_redis_status", check_redis_status, {"config_text": config_text})}

@legacy_router.post("/api/db/mssql")
def api_mssql(request: Request, host: str = Form("127.0.0.1"), port: int = Form(1433),
                    user: str = Form("sa"), password: str = Form("")):
    config_text = _db_parameters(request, host, port, user=user, password=password)
    return {"result": invoke_read("check_mssql_status", check_mssql_status, {"config_text": config_text})}

@legacy_router.post("/api/db/oracle")
def api_oracle(request: Request, host: str = Form("127.0.0.1"), port: int = Form(1521),
                     user: str = Form("system"), password: str = Form(""), service: str = Form("orcl")):
    config_text = _db_parameters(request, host, port, user=user, password=password, service=service)
    return {"result": invoke_read("check_oracle_status", check_oracle_status, {"config_text": config_text})}


# ============ 安全基线 API ============

@legacy_router.post("/api/sec/ssh")
def api_sec_ssh(): return {"result": invoke_read("audit_ssh_config", audit_ssh_config, {})}
@legacy_router.post("/api/sec/login")
def api_sec_login(): return {"result": invoke_read("check_failed_logins", check_failed_logins, {})}
@legacy_router.post("/api/sec/firewall")
def api_sec_fw(): return {"result": invoke_read("audit_firewall_rules", audit_firewall_rules, {})}
@legacy_router.post("/api/sec/ports")
def api_sec_ports(): return {"result": invoke_read("check_listening_ports", check_listening_ports, {})}
@legacy_router.post("/api/sec/cron")
def api_sec_cron(): return {"result": invoke_read("audit_cron_jobs", audit_cron_jobs, {})}
@legacy_router.post("/api/sec/all")
def api_sec_all():
    result = (
        "=" * 55 + "\n  全量安全基线审计报告\n" + "=" * 55 + "\n\n" +
        invoke_read("audit_ssh_config", audit_ssh_config, {}) + "\n\n" + invoke_read("check_failed_logins", check_failed_logins, {}) + "\n\n" +
        invoke_read("audit_firewall_rules", audit_firewall_rules, {}) + "\n\n" + invoke_read("check_listening_ports", check_listening_ports, {}) + "\n\n" +
        invoke_read("audit_cron_jobs", audit_cron_jobs, {})
    )
    return {"result": result}


# ============ 实时监控仪表盘 API ============

@legacy_router.get("/api/dashboard/metrics")
async def api_dashboard_metrics():
    """返回最新一次巡检的结构化指标，仪表盘首次加载和手动刷新时调用"""
    metrics = dashboard_manager.get_latest()
    if metrics is None:
        return {"timestamp": None, "summary": None, "checks": [], "alerts": [], "mode": None}
    return metrics


@legacy_router.get("/api/dashboard/stream")
async def api_dashboard_stream():
    """
    SSE 实时推送端点。
    浏览器通过 EventSource 连接，每次巡检完成后自动收到结构化指标。
    每 30 秒发送一次心跳保持连接。
    """
    import asyncio
    import json as _json

    async def event_generator():
        q = dashboard_manager.subscribe()
        try:
            while True:
                try:
                    data = await asyncio.wait_for(q.get(), timeout=30)
                    yield f"data: {_json.dumps(data, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    # 心跳保活
                    yield ": heartbeat\n\n"
        except asyncio.CancelledError:
            pass
        finally:
            dashboard_manager.unsubscribe(q)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",  # 禁用 Nginx 缓冲
        },
    )


@legacy_router.get("/api/dashboard/history")
async def api_dashboard_history(minutes: int = Query(60, ge=1, le=1440)):
    """返回最近 N 分钟的时间序列数据，供趋势图表使用"""
    timeline = dashboard_manager.get_history(minutes)
    return {"timeline": timeline}


def _save_api_key_to_env(api_key: str) -> bool:
    """把 API Key 写入 .env 文件（不回写 config.yaml 明文），并注入当前进程环境。"""
    if not api_key or any(c in api_key for c in "\r\n\0"):
        return False
    try:
        from utils.config import PROJECT_ROOT
        env_file = os.path.join(PROJECT_ROOT, ".env")
        lines = []
        if os.path.exists(env_file):
            with open(env_file, "r", encoding="utf-8") as f:
                lines = f.readlines()
        other = [line for line in lines if line.partition("=")[0].strip() != "OA_LLM_API_KEY"]
        content = "".join(other)
        if content and not content.endswith("\n"):
            content += "\n"
        atomic_text(env_file, content + f"OA_LLM_API_KEY={api_key}\n")
        os.environ["OA_LLM_API_KEY"] = api_key  # 热切换立即生效
        logger.info("API Key 已写入 .env（config.yaml 保持占位符）")
        return True
    except Exception as e:  # noqa: BLE001
        logger.warning("API Key 写入 .env 失败: %s", e)
        return False

# ============ 系统配置 API ============

def _persist_model_config(updates: dict, key: str) -> str:
    from utils.config import PROJECT_ROOT
    envfile = Path(PROJECT_ROOT) / ".env"
    with _CONFIG_LOCK:
        previous = os.environ.get("OA_LLM_API_KEY")
        original = envfile.read_text(encoding="utf-8") if key and envfile.exists() else None
        if key and not _save_api_key_to_env(key):
            return "API Key 写入 .env 失败，未保存配置"
        try:
            if app_config.update_file(updates):
                return ""
        except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError):
            logger.warning("模型配置更新失败")
        if key:
            if previous is None:
                os.environ.pop("OA_LLM_API_KEY", None)
            else:
                os.environ["OA_LLM_API_KEY"] = previous
            if original is None:
                envfile.unlink(missing_ok=True)
            else:
                atomic_text(envfile, original)
        return "配置文件写入失败，请检查 config.yaml 是否被占用"


@legacy_router.get("/api/config/model")
def api_model_info():
    provider = app_config.get("llm.provider", "ollama")
    prefix = "llm.ollama" if provider == "ollama" else "llm"
    return {"provider": provider, "model": app_config.get(prefix + ".model", "")}


@legacy_router.post("/api/config/save")
def api_config_save(
    provider: str = Form(...),
    api_key: str = Form(""),
    base_url: str = Form(""),
    model: str = Form(""),
):
    """
    保存 LLM 配置到 config.yaml 并热切换。
    provider: ollama / deepseek
    """
    if os.getenv("OA_CONFIG_READONLY", "").lower() in {"1", "true", "yes"}:
        raise HTTPException(403, "部署配置为只读，请由管理员在部署端更新")
    valid_providers = {"ollama", "deepseek", "qwen", "openai"}
    if provider not in valid_providers:
        return {"ok": False, "error": f"无效的 provider: {provider}，支持: {', '.join(valid_providers)}"}

    if any(c in s for s in (model, api_key, base_url) for c in ("\r", "\n", "\0", "${")):
        raise HTTPException(422, "配置包含非法字符")
    if len(model) > 128 or len(api_key) > 1024 or len(base_url) > 512:
        raise HTTPException(422, "配置值过长")
    if provider != "ollama" and not base_url:
        if provider == app_config.get("llm.provider"):
            base_url = app_config.get("llm.base_url", "")
        if not base_url and provider == "deepseek":
            base_url = "https://api.deepseek.com/v1"
        if not base_url:
            raise HTTPException(422, "请提供该服务商的模型地址")
    if provider in {"openai", "qwen"} and not model:
        raise HTTPException(422, "请提供模型名称")
    if base_url:
        try:
            url = urlsplit(base_url)
            valid = (url.hostname and not url.username and not url.password and not url.query and not url.fragment
                     and url.scheme in ({"http", "https"} if provider == "ollama" else {"https"})
                     and (url.port is None or url.port > 0))
        except ValueError:
            valid = False
        if not valid:
            raise HTTPException(422, "模型地址无效，云端需使用 HTTPS")
        if provider != "ollama" and not api_key and base_url != app_config.get("llm.base_url"):
            raise HTTPException(422, "更改模型地址时需重新提供密钥")
    # 构建要更新的配置项
    updates = {"llm.provider": provider}

    if provider == "ollama":
        updates["llm.ollama.model"] = model or "qwen3:8b"
        updates["llm.ollama.base_url"] = base_url or "http://localhost:11434/v1"
        updates["llm.ollama.api_key"] = "ollama"
    else:
        updates["llm.model"] = model or "deepseek-chat"
        updates["llm.base_url"] = base_url
    error = _persist_model_config(updates, api_key if provider != "ollama" else "")
    if error:
        return {"ok": False, "error": error}

    # 热切换：重置知识库引擎状态，后台按新配置重新预热
    global _kb_agent, _kb_generation, _kb_init_generation
    with _kb_lock:
        _kb_agent = None
        _kb_generation += 1              # 使进行中的旧预热线程结果作废
        _kb_init_generation = None
        _kb_state.update(state="loading", error=None)
    _prewarm_kb()

    logger.info(f"LLM 配置已热切换: provider={provider}, model={model or updates.get('llm.model', updates.get('llm.ollama.model', ''))}")
    return {
        "ok": True,
        "provider": provider,
        "model": model or (updates.get("llm.model") or updates.get("llm.ollama.model", "")),
    }


# ============ 知识库 API（需 LLM 初始化后可用）============

# 知识库 Agent 需要嵌入模型（首次加载约 20~40 秒）。
# 启动时后台预热 + 线程安全懒加载 + 就绪状态机。
import threading as _threading

_kb_agent = None
_kb_lock = _threading.Lock()
_CONFIG_LOCK = _threading.Lock()
_inspection_lock = _threading.Lock()
_active_chats: set[str] = set()
_chat_lock = _threading.Lock()
_batch_slots = _threading.BoundedSemaphore(2)


@contextmanager
def _reserve_chat(key):
    with _chat_lock:
        if key in _active_chats:
            raise HTTPException(409, "当前对话仍在生成回答")
        _active_chats.add(key)
    try:
        yield
    finally:
        with _chat_lock:
            _active_chats.discard(key)

_kb_generation = 0            # 热切换代数：用于丢弃按旧配置构建的过期实例
_kb_init_generation = None    # 正在初始化的代数；None = 空闲
_kb_state = {"state": "loading", "error": None}   # loading | ready | unavailable

# 知识库变更操作互斥（导入/删除/清空串行化，防止并发破坏向量索引与图谱）
_KB_MUTATION_LOCK = _threading.Lock()

# SSE 流式生成器结束哨兵（避免 StopIteration 穿越线程边界引发 RuntimeError）
_STREAM_END = object()


def _next_or_end(iterator):
    """在线程池中安全取下一个 token；迭代结束时返回 _STREAM_END 哨兵。"""
    try:
        return next(iterator)
    except StopIteration:
        return _STREAM_END


def _build_kb_agent():
    """按 provider 路由构建 KnowledgeBaseAgent；未配置时返回 (None, 原因)。"""
    from agents.knowledge_agent import KnowledgeBaseAgent

    provider = app_config.get("llm.provider", "ollama")
    if provider == "ollama":
        api_key = "ollama"
        base_url = app_config.get("llm.ollama.base_url", "http://localhost:11434/v1")
        model = app_config.get("llm.ollama.model", "qwen3:8b")
    else:
        api_key = app_config.get("llm.api_key", "")
        base_url = app_config.get("llm.base_url", "")
        model = app_config.get("llm.model", "")
        if not api_key:
            return None, "未配置 LLM API Key（请在 .env 中设置 OA_LLM_API_KEY）"
    kb = KnowledgeBaseAgent(llm_api_key=api_key, llm_base_url=base_url, llm_model=model)
    return kb, None


def get_kb_agent():
    """线程安全获取 KB Agent（多线程同时请求只会初始化一次）。

    返回 None 的三种情形：
      - 另一线程正在初始化（state=loading，端点应返回"初始化中"提示）
      - 初始化失败 / 模型不可用（state=unavailable）
      - LLM 未配置（state=unavailable）
    """
    global _kb_agent, _kb_init_generation
    if _kb_agent is not None:
        return _kb_agent
    with _kb_lock:
        if _kb_agent is not None:            # double-check
            return _kb_agent
        if _kb_state.get("state") == "unavailable":
            # 粘性不可用：初始化失败后不再随请求重试（避免每次请求都阻塞 20~40s），
            # 仅通过配置热切换或重启应用恢复
            return None
        if _kb_init_generation is not None:  # 已有线程在初始化（20~40s）
            return None
        _kb_init_generation = _kb_generation
        _kb_state.update(state="loading", error=None)
        gen = _kb_generation
    kb = None
    try:
        kb, err = _build_kb_agent()
        with _kb_lock:
            if gen == _kb_generation:
                if kb is None:
                    _kb_state.update(state="unavailable", error=err or "知识库引擎初始化失败")
                else:
                    _kb_agent = kb
                    _kb_state.update(state="ready", error=None)
            else:
                # 热切换已重置：丢弃按旧配置构建的实例，释放资源
                if kb is not None:
                    try:
                        kb.close()
                    except Exception:  # noqa: BLE001
                        pass
                kb = None
    except Exception as e:
        logger.error("知识库Agent初始化失败: %s", e)
        with _kb_lock:
            if gen == _kb_generation:
                if "unable to open database file" in str(e).lower():
                    error = "数据库无法打开，请检查数据目录、临时目录及写入权限"
                elif "模型加载失败" in str(e):
                    error = "模型加载失败，请检查依赖与服务日志"
                else:
                    error = "知识库初始化失败，请检查依赖与服务日志"
                _kb_state.update(state="unavailable", error=error)
        return None
    finally:
        with _kb_lock:
            if _kb_init_generation == gen:
                _kb_init_generation = None
    if kb is None or gen != _kb_generation:
        return None
    logger.info("知识库引擎初始化完成（ready）")
    return kb


def _prewarm_kb():
    """后台线程预热 KB Agent（不阻塞服务启动）。"""
    _threading.Thread(target=get_kb_agent, daemon=True, name="kb-prewarm").start()


def _kb_not_ready():
    """KB 未就绪时的统一状态与提示文案。返回 (state, msg)。"""
    if _kb_state.get("state") == "unavailable":
        return "unavailable", "知识库引擎不可用：" + (_kb_state.get("error") or "请检查 LLM 配置")
    return "loading", "知识库引擎正在初始化（首次加载嵌入模型约 20~40 秒），请稍候…"

@legacy_router.post("/api/kb/ask")
def api_kb_ask(question: str = Form(..., max_length=8000)):
    """单轮问答。同步 def：FastAPI 自动在线程池执行（RAG 2.0 P1 修复：不再阻塞事件循环）。"""
    kb = get_kb_agent()
    if kb is None:
        state, msg = _kb_not_ready()
        return {"state": state, "result": msg}
    return {"result": kb.query(question)}

@legacy_router.post("/api/kb/import")
def api_kb_import(file: UploadFile = File(...)):
    """文档导入（同步 def → 线程池；变更操作互斥锁串行化）。"""
    kb = get_kb_agent()
    if kb is None:
        state, msg = _kb_not_ready()
        return JSONResponse({"state": state, "detail": msg, "result": msg}, status_code=503)
    from utils.ocr import SUPPORTED_IMAGE_EXTS

    safe_name = Path((file.filename or "").replace("\\", "/")).name
    allowed = SUPPORTED_IMAGE_EXTS | {".pdf", ".pptx", ".docx", ".htm", ".html", ".txt", ".md", ".markdown"}
    if (Path(safe_name).suffix.lower() not in allowed or ":" in safe_name or len(safe_name) > 200
            or Path(safe_name).is_reserved() or any(ord(c) < 32 for c in safe_name)):
        raise HTTPException(422, "不支持的文件名或格式")
    uploads = Path(data_override() or "data") / "uploads"
    uploads.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=uploads) as folder:
        file_path = Path(folder) / safe_name
        with file_path.open("xb") as out:
            while chunk := file.file.read(1024 * 1024):
                if out.tell() + len(chunk) > 20 * 1024 * 1024:
                    raise HTTPException(413, "知识库文件不能超过 20 MiB")
                out.write(chunk)
        with _KB_MUTATION_LOCK:
            result = kb.import_document(str(file_path))
    if isinstance(result, str) and result.startswith("[错误]"):
        raise HTTPException(422, "导入未完成，请检查文档内容与服务日志")
    return {"result": result}

@legacy_router.get("/api/kb/list")
def api_kb_list():
    kb = get_kb_agent()
    if kb is None:
        state, msg = _kb_not_ready()
        return {"state": state, "result": msg}
    return {"result": kb.list_documents()}

@legacy_router.get("/api/kb/stats")
def api_kb_stats():
    kb = get_kb_agent()
    if kb is None:
        state, msg = _kb_not_ready()
        return {"state": state, "result": msg}
    return {"result": kb.get_stats()}

@legacy_router.get("/api/kb/document/{doc_name}")
def api_kb_document(doc_name: str):
    """获取指定文档的完整内容（同步 def → 线程池）。"""
    kb = get_kb_agent()
    if kb is None:
        state, msg = _kb_not_ready()
        return {"state": state, "result": msg}
    # URL 解码
    from urllib.parse import unquote
    return {"result": kb.get_document_text(unquote(doc_name))}

@legacy_router.post("/api/kb/delete")
def api_kb_delete(request: Request, doc_name: str = Form(..., max_length=255)):
    """删除文档（同步 def → 线程池；变更操作互斥锁串行化）。"""
    kb = get_kb_agent()
    if kb is None:
        state, msg = _kb_not_ready()
        return {"state": state, "result": msg}
    require_confirmation(request, doc_name)
    with _KB_MUTATION_LOCK:
        return {"result": kb.delete_document(doc_name)}

@legacy_router.post("/api/kb/clear")
def api_kb_clear(request: Request):
    """清空知识库（同步 def → 线程池；变更操作互斥锁串行化）。"""
    kb = get_kb_agent()
    if kb is None:
        state, msg = _kb_not_ready()
        return {"state": state, "result": msg}
    require_confirmation(request)
    with _KB_MUTATION_LOCK:
        return {"result": kb.clear_knowledge_base()}


# ============ 对话 Chat API (v2.4) ============

@legacy_router.post("/api/kb/chat")
def api_kb_chat(
    request: Request,
    message: str = Form(..., min_length=1, max_length=8000),
    conversation_id: str = Form("default"),
):
    """
    多轮对话问答（带记忆）。

    Args:
        message: 用户消息
        conversation_id: 对话 ID，不同 ID 独立记忆。默认 "default"
    """
    kb = get_kb_agent()
    if kb is None:
        state, msg = _kb_not_ready()
        return {"answer": msg, "state": state, "conversation_id": conversation_id}
    key = conversation_key(request, conversation_id)
    with _reserve_chat(key):
        answer = kb.chat(message, conversation_id=key)
    return {"answer": answer, "conversation_id": conversation_id}

@legacy_router.post("/api/kb/chat/stream")
async def api_kb_chat_stream(
    request: Request,
    message: str = Form(..., min_length=1, max_length=8000),
    conversation_id: str = Form("default"),
):
    """SSE 流式问答：逐 token 推送最终回答。"""
    import json as _json

    key = conversation_key(request, conversation_id)
    kb = await run_in_threadpool(get_kb_agent)

    async def event_gen():
        if kb is None:
            state, msg = _kb_not_ready()
            yield f"data: {_json.dumps({'error': msg, 'state': state}, ensure_ascii=False)}\n\n"
            return
        try:
            with _reserve_chat(key):
                answer = await run_in_threadpool(kb.chat, message, conversation_id=key, stream=True)
                gen = iter([answer] if isinstance(answer, str) else answer)
                try:
                    while True:
                        chunk = await run_in_threadpool(_next_or_end, gen)
                        if chunk is _STREAM_END:
                            break
                        yield f"data: {_json.dumps({'delta': chunk}, ensure_ascii=False)}\n\n"
                    yield f"data: {_json.dumps({'done': True, 'conversation_id': conversation_id}, ensure_ascii=False)}\n\n"
                finally:
                    if hasattr(gen, "close"):
                        gen.close()
        except Exception as exc:
            logger.warning("流式问答异常 type=%s", type(exc).__name__)
            msg = exc.detail if isinstance(exc, HTTPException) else "流式中断"
            yield f"data: {_json.dumps({'error': msg}, ensure_ascii=False)}\n\n"

    return StreamingResponse(event_gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@legacy_router.post("/api/kb/chat/clear")
def api_kb_chat_clear(request: Request, conversation_id: str = Form("default")):
    """清除指定对话的历史记录。"""
    kb = get_kb_agent()
    if kb is None:
        return {"ok": False}
    key = conversation_key(request, conversation_id)
    with _reserve_chat(key):
        kb.clear_conversation(key)
    return {"ok": True, "conversation_id": conversation_id}


@legacy_router.get("/api/kb/chat/history")
def api_kb_chat_history(request: Request, conversation_id: str = "default"):
    """获取对话历史。"""
    rows = db.get_conversation_messages(conversation_key(request, conversation_id))
    return {"messages": [{"role": r["role"], "content": r["content"]} for r in rows]}

@legacy_router.get("/api/kb/conversations")
def api_kb_conversations(request: Request, limit: int = 50):
    scope = owner(request)
    rows = db.list_conversations(max(1, min(100, limit)), owner=scope)
    for row in rows:
        if scope:
            row["id"] = row["id"].removeprefix(f"@{scope}:")
    return {"conversations": rows}


@legacy_router.post("/api/kb/conversation")
def api_kb_conversation_create(request: Request):
    """新建对话，返回新对话 ID。"""
    conv_id = uuid.uuid4().hex
    db.create_conversation("新对话", conversation_key(request, conv_id))
    return {"ok": True, "conversation_id": conv_id, "title": "新对话"}


@legacy_router.post("/api/kb/conversation/delete")
def api_kb_conversation_delete(request: Request, conversation_id: str = Form(...)):
    """删除对话及其全部消息。"""
    key = conversation_key(request, conversation_id)
    with _reserve_chat(key):
        ok = db.delete_conversation(key)
    return {"ok": ok, "conversation_id": conversation_id}


@legacy_router.post("/api/kb/conversation/rename")
def api_kb_conversation_rename(
    request: Request,
    conversation_id: str = Form(...),
    title: str = Form(...),
):
    """重命名对话标题。"""
    ok = db.rename_conversation(conversation_key(request, conversation_id), title.strip() or "新对话")
    return {"ok": ok, "conversation_id": conversation_id, "title": title}


# ============ 批量问答 API (v2.4) ============

@legacy_router.post("/api/kb/batch-ask")
def api_kb_batch_ask(questions: str = Form("", max_length=80000)):
    """
    批量处理多个问题（最多 20 题并行，内部线程池）。同步 def → 外层线程池。

    Args:
        questions: 换行分隔的问题列表
    """
    kb = get_kb_agent()
    if kb is None:
        state, msg = _kb_not_ready()
        return {"results": [], "error": msg, "state": state}

    question_list = [q.strip() for q in questions.split("\n") if q.strip()]
    if not question_list:
        return {"results": [], "error": "未提供有效问题"}

    max_batch = min(20, max(1, int(app_config.get("knowledge_base.agentic_rag.batch_max_questions", 20))))
    if len(question_list) > max_batch:
        question_list = question_list[:max_batch]

    import concurrent.futures
    import contextvars

    if any(len(q) > 8000 for q in question_list):
        raise HTTPException(422, "单个问题过长")
    max_workers = max(1, min(5, len(question_list), int(app_config.get("knowledge_base.agentic_rag.parallel_workers", 5))))
    if not _batch_slots.acquire(blocking=False):
        raise HTTPException(429, "批量任务繁忙，请稍后重试")
    results = []
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=max_workers) as executor:
            futures = {q: executor.submit(contextvars.copy_context().run, kb.query, q)
                       for q in dict.fromkeys(question_list)}
            for q in question_list:
                try:
                    answer = futures[q].result()
                except Exception as exc:
                    logger.warning("批量问答异常 type=%s", type(exc).__name__)
                    answer = "[错误] 暂时无法生成回答"
                results.append({"question": q, "answer": answer})
    finally:
        _batch_slots.release()

    return {"results": results, "total": len(results)}


# ============ 知识图谱 API (v2.4) ============

def _get_kg_store():
    """获取知识图谱存储实例（从 KB Agent 中提取）。"""
    kb = get_kb_agent()
    if kb is None:
        return None
    if not hasattr(kb, "kg_store") or kb.kg_store is None:
        return None
    if kb.kg_store.graph.number_of_nodes() == 0:
        return None
    return kb.kg_store


@legacy_router.post("/api/kg/search")
def api_kg_search(query: str = Form("", max_length=200), entity_type: str = Form(None)):
    """搜索知识图谱中的实体（按名称/描述）。"""
    store = _get_kg_store()
    if store is None:
        return JSONResponse(
            {"error": "知识图谱不可用。请先导入文档以构建图谱。"},
            status_code=503,
        )
    etype = entity_type if entity_type and entity_type != "all" else None
    results = store.search_nodes(query, entity_type=etype, limit=30)
    stats = store.get_stats().copy()
    stats.pop("storage_dir", None)
    return {
        "results": results,
        "total": len(results),
        "stats": stats,
    }


@legacy_router.post("/api/kg/explore")
def api_kg_explore(node_id: str = Form(..., max_length=100), depth: int = Form(2, ge=0),
                   mode: str = Form("all"), relation: str = Form(""), minimum: float = Form(0, ge=0, le=1),
                   offset: int = Form(0, ge=0)):
    """提取以指定节点为中心的子图（供可视化）。"""
    store = _get_kg_store()
    if store is None:
        return JSONResponse(
            {"error": "知识图谱不可用"},
            status_code=503,
        )
    from knowledge_graph.retriever import VIEWS, RELATIONS
    if mode not in VIEWS or (relation and relation not in RELATIONS):
        raise HTTPException(422, "不支持的图谱筛选")
    if hasattr(store, "overview"):
        if node_id == "*":
            subgraph = store.overview(mode, relation, minimum, offset)
        else:
            subgraph = store.extract_subgraph(node_id, depth, mode, relation, minimum)
    elif node_id == "*":
        subgraph = {"nodes": store.search_nodes("", limit=60), "edges": []}
    else:
        subgraph = store.extract_subgraph(node_id, depth=min(depth, 5))
    return {"subgraph": subgraph}


@legacy_router.post("/api/kg/path")
def api_kg_path(source: str = Form(..., max_length=160), target: str = Form(..., max_length=160),
                mode: str = Form("semantic")):
    """查找两个实体之间的最短路径。"""
    store = _get_kg_store()
    if store is None:
        return JSONResponse(
            {"error": "知识图谱不可用"},
            status_code=503,
        )
    from knowledge_graph.retriever import VIEWS
    if mode not in VIEWS:
        raise HTTPException(422, "不支持的路径类型")
    result = (store.find_shortest_path(source, target, mode) if hasattr(store, "overview")
              else store.find_shortest_path(source, target))
    if result.get("error"):
        return {"error": result["error"], "path": [], "length": -1}
    return {"path": result["path"], "length": result["length"], "nodes": result.get("nodes", []), "edges": result.get("edges", [])}


@legacy_router.get("/api/kg/stats")
def api_kg_stats():
    """获取知识图谱统计信息。"""
    store = _get_kg_store()
    if store is None:
        return {
            "available": False,
            "message": "知识图谱不可用。请先导入文档或启用 kg.enabled。",
        }
    stats = store.get_stats()
    if hasattr(store, "overview"):
        from knowledge_graph.schema import RELATIONS
        stats["labels"] = {k: v[0] for k, v in RELATIONS.items()}
    stats.pop("storage_dir", None)
    stats["available"] = True
    return stats


# ============ 运维命令大全 API ============

@legacy_router.get("/api/commands")
def api_commands():
    """
    返回运维常用命令大全数据。
    前端优先使用静态 commands.js 加载，此端点作为备用/扩展接口。
    数据来源: ui/static/commands.js 中的 OPS_COMMANDS 对象。
    """
    import json as _json
    import re

    commands_path = os.path.join(BASE_DIR, "static", "commands.js")
    try:
        with open(commands_path, "r", encoding="utf-8") as f:
            content = f.read()
        # 提取 JS 对象: OPS_COMMANDS = { ... }（文件顶部 const 声明）
        # 按大括号配对截取第一个完整对象，避免把文件里后续的搜索工具函数
        # 也切进 JSON 导致 "Extra data" 解析失败
        first_brace = content.index("{")
        depth = 0
        end = None
        for pos in range(first_brace, len(content)):
            char = content[pos]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    end = pos + 1
                    break
        if end is None:
            raise ValueError("命令数据中未找到完整的 OPS_COMMANDS 对象")
        js_obj = content[first_brace:end]
        # 移除 JS 注释 (只移除行首 // 注释,避免误删 URL 中的 //)
        js_obj = re.sub(r'^\s*//.*$', '', js_obj, flags=re.MULTILINE)
        js_obj = re.sub(r'/\*.*?\*/', '', js_obj, flags=re.DOTALL)
        # 将 JS 对象键名加引号以符合 JSON 规范 (word: → "word":)
        js_obj = re.sub(r'([\{,]\s*)(\w+)\s*:', r'\1"\2":', js_obj)
        data = _json.loads(js_obj)
        return data
    except Exception as e:
        logger.error(f"加载命令数据失败: {e}")
        return {"categories": [], "commands": [], "error": "命令参考资源不可用"}


# ============ 启动入口 ============

app = create_app()

def run_server(host: str = "127.0.0.1", port: int = 7860, enable_background_services: bool | None = None):
    try:
        enforce_startup_security(app_config, host)
    except SecurityGateError as exc:
        print(f"[安全门禁] 拒绝启动：{exc}")
        print("修复方式：在 .env 设置 OA_AUTH_PASSWORD（非默认强密码），或改绑 127.0.0.1（仅本机访问）。")
        raise SystemExit(1) from None
    uvicorn.run(create_app(enable_background_services), host=host, port=port, log_level="info", proxy_headers=False)


if __name__ == "__main__":
    run_server()
