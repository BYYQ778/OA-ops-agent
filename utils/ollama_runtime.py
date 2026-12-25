"""Local Ollama startup. Never change system settings or stop a shared server."""
import json
import logging
import os
from pathlib import Path
import shutil
import subprocess
import time
from urllib.parse import urlsplit
import urllib.request

log = logging.getLogger(__name__)


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def _request(url, body=None, timeout=2):
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    req = urllib.request.Request(url, data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"})
    with opener.open(req, timeout=timeout) as response:
        return json.load(response)


def _ready(root):
    try:
        return bool(_request(root + "/api/version").get("version"))
    except (OSError, ValueError, AttributeError):
        return False


def _child_env(root):
    from utils.config import data_override, get_app_root

    # The Windows runner creates scratch files even during CUDA discovery.
    # Do not pass the project's dotenv credentials or change the parent's TEMP.
    scratch = Path(data_override() or Path(get_app_root()) / "data").resolve() / "runtime-tmp" / "ollama"
    scratch.mkdir(parents=True, exist_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("OA_")}
    env.setdefault("OLLAMA_KEEP_ALIVE", "15m")
    env.update(OLLAMA_HOST=urlsplit(root).netloc, TEMP=str(scratch), TMP=str(scratch), TMPDIR=str(scratch))
    return env


def _start(root):
    exe = shutil.which("ollama") or next((path for path in (
        r"E:\Ollama\ollama.exe", os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"),
        r"C:\Program Files\Ollama\ollama.exe",
    ) if os.path.isfile(path)), None)
    if not exe:
        raise FileNotFoundError("ollama")
    log.info("启动本机 Ollama %s", root)
    return subprocess.Popen(
        [exe, "serve"], env=_child_env(root),
        cwd=str(Path(exe).resolve().parent), stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, close_fds=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )


def _wait_ready(root, proc):
    deadline = time.monotonic() + 40
    while proc.poll() is None and time.monotonic() < deadline:
        if _ready(root):
            return True
        time.sleep(0.4)
    return False


def _has_nvidia():
    try:
        result = subprocess.run(["nvidia-smi", "-L"], timeout=5, capture_output=True,
                                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        return result.returncode == 0 and b"GPU " in result.stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


def device(row):
    size, vram = row.get("size"), row.get("size_vram")
    if not size or vram is None:
        return "unknown"
    return "gpu" if vram >= size else "mixed" if vram else "cpu"


def warmup(root, model, request=_request):
    start = time.monotonic()
    request(root + "/api/generate", {"model": model, "stream": False, "keep_alive": "15m"}, timeout=120)
    rows = request(root + "/api/ps").get("models", [])
    row = next((r for r in rows if r.get("name") in (model, model + ":latest")), {})
    kind = device(row)
    # An empty /generate loads weights but does not exercise the chat template and first decoding step.
    if kind in {"gpu", "mixed"} and model.lower().split(":")[0] == "qwen3":
        try:
            request(root + "/v1/chat/completions", {
                "model": model, "stream": False, "max_tokens": 1, "reasoning_effort": "none",
                "messages": [{"role": "user", "content": "OK"}],
            }, timeout=20)
        except (OSError, ValueError) as exc:
            log.warning("对话预热未完成 type=%s", type(exc).__name__)
    log.log(logging.INFO if kind == "gpu" else logging.WARNING,
            "Ollama 预热 device=%s VRAM=%s/%s bytes 耗时=%.2fs",
            kind, row.get("size_vram"), row.get("size"), time.monotonic() - start)
    return kind, len(rows) == 1 and bool(row)


def _unload(root, model):
    _request(root + "/api/generate", {"model": model, "keep_alive": 0, "stream": False}, timeout=10)
    return _request(root + "/api/ps").get("models") == []


def ensure(base, model, *, can_retry=lambda: True):
    """Called in a background thread. A failed preload must not disable retrieval."""
    ready = False
    try:
        parsed = urlsplit(base)
        if (parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "localhost")
                or parsed.username is not None or parsed.query or parsed.fragment
                or parsed.path.rstrip("/") not in ("", "/v1") or not parsed.port):
            return False
        root = f"http://127.0.0.1:{parsed.port}"
        ready = _ready(root)
        for attempt in range(2):
            proc = None
            if not ready:
                proc = _start(root)
                ready = _wait_ready(root, proc)
                if not ready:
                    log.warning("Ollama 启动未就绪，保留检索功能")
                    return False
            kind, exclusive = warmup(root, model)
            if (kind != "cpu" or not exclusive or proc is None or attempt
                    or proc.poll() is not None or not _has_nvidia() or not can_retry()):
                break
            # Only retry our own new instance during startup, before serving KB traffic.
            if not _unload(root, model) or proc.poll() is not None:
                break
            log.warning("检测到 NVIDIA 但预热仅使用 CPU，重试本次启动的 Ollama")
            proc.terminate()
            proc.wait(timeout=5)
            ready = False
        return ready
    except Exception as exc:
        log.warning("Ollama 启动或预热异常 type=%s，保留检索功能", type(exc).__name__)
        return ready
