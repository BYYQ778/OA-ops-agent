# -*- coding: utf-8 -*-
"""
OA运维智能Agent — 桌面版启动器
================================
双击桌面图标 -> 立即显示本地服务管理小窗口，服务就绪后打开工作台。
--isolated-edge 使用当前用户的 OA 专用 Edge 配置。未指定时沿用系统默认浏览器。
--project-backend 让系统 Python 管理窗口，项目 env_new 负责运行后端。
默认不再创建独立的 Edge 应用窗口，避免 Edge 渲染沙箱、权限提示和白屏带来的兼容性问题。
小窗口提供：打开工作台、最小化、退出服务（关闭窗口同样会停止本次启动的服务）。

如设置 OA_DESKTOP_ENGINE=webview，仍可使用旧 PyWebView 壳做兼容验证。

支持两种运行方式：
  源码运行:   python desktop_app.py / pythonw desktop_app.py
  PyInstaller: 打包后的 OA运维Agent.exe（数据/配置/日志在 exe 同目录）

架构（进程隔离，避免 GUI 与 torch/onnxruntime 原生库冲突）：
  - 主进程：启动后端、等待健康检查、显示服务管理窗口并用默认浏览器打开工作台
  - 后端进程：自我派生（--backend 参数），运行 uvicorn + 全部 AI 依赖
  源码模式下后端子进程 = pythonw desktop_app.py --backend
  打包模式下后端子进程 = OA运维Agent.exe --backend

特性:
    - 单实例保护：重复双击只激活已有服务窗口，不会重复启动后台
    - 启动小窗立即显示进度，支持最小化和取消启动
    - 就绪后使用系统默认浏览器打开工作台，并轮询健康检查
    - 关闭窗口 / 退出服务 = 优雅退出（通过父管道通知后端退出并确认端口释放）
    - 首次运行自动从内置资源生成 config.yaml / .env.example
    - 日志: data/desktop.log（桌面壳）、data/backend.log（后端/控制台输出）
"""

import os
import sys
import time
import socket
import logging
import subprocess
import threading
import urllib.request

# ========== 路径与冻结环境 ==========
FROZEN = getattr(sys, "frozen", False)
if FROZEN:
    APP_DIR = os.path.dirname(sys.executable)          # exe 所在目录（可写：数据/配置/日志）
    BUNDLE_DIR = getattr(sys, "_MEIPASS", APP_DIR)     # 解包资源目录（模板/静态/默认配置/图标/离线模型）
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    BUNDLE_DIR = APP_DIR

os.chdir(APP_DIR)  # 统一工作目录，保证相对路径数据落在 APP_DIR 下

# pythonw / windowed exe 无控制台时，把 stdout/stderr 重定向到 backend.log
if sys.stdout is None or sys.stderr is None:
    os.makedirs(os.path.join(APP_DIR, "data"), exist_ok=True)
    _stdio = open(os.path.join(APP_DIR, "data", "backend.log"), "a", encoding="utf-8", buffering=1)
    if sys.stdout is None:
        sys.stdout = _stdio
    if sys.stderr is None:
        sys.stderr = _stdio

# 离线模型目录：优先使用打包内置的 models/hf（HF_HOME），找不到则用系统缓存
_models_dir = os.path.join(BUNDLE_DIR, "models", "hf")
if os.path.isdir(os.path.join(_models_dir, "hub")):
    os.environ["HF_HOME"] = _models_dir
    os.environ.setdefault("HF_HUB_OFFLINE", "1")
    os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

# 方案A（外置业务代码）：优先从 exe 同目录 app/ 加载 ui/agents/utils/main，
# 更新这些模块无需重新打包（源码模式无 app/ 目录，走原有项目根路径）。
# 注意：必须在 BUNDLE_DIR 之后插入，确保 app 目录位于 sys.path 最前，
# 压过冻结在 PYZ 中的兜底副本（否则 PyiFrozenFinder 会优先命中 PYZ）。
sys.path.insert(0, BUNDLE_DIR)

EXTERNAL_APP_DIR = os.path.join(APP_DIR, "app")
if os.path.isdir(EXTERNAL_APP_DIR):
    sys.path.insert(0, EXTERNAL_APP_DIR)

# ========== 日志 ==========
os.makedirs(os.path.join(APP_DIR, "data"), exist_ok=True)
LOG_FILE = os.path.join(APP_DIR, "data", "desktop.log")
logging.basicConfig(
    filename=LOG_FILE,
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    encoding="utf-8",
)
log = logging.getLogger("desktop")


def _ensure_config():
    """首次运行：把打包内置的 config.yaml / .env.example 复制到 APP_DIR。"""
    import shutil
    for name in ("config.yaml", ".env.example"):
        target = os.path.join(APP_DIR, name)
        bundled = os.path.join(BUNDLE_DIR, name)
        if not os.path.exists(target) and os.path.exists(bundled):
            try:
                shutil.copy2(bundled, target)
                log.info("已生成 %s（来自内置默认配置）", target)
            except Exception as e:  # noqa: BLE001
                log.warning("生成 %s 失败: %s", target, e)


def _read_port():
    """从 config.yaml 读取 server.port（yaml 失败时正则兜底）。"""
    cfg_path = os.path.join(APP_DIR, "config.yaml")
    try:
        import yaml
        with open(cfg_path, "r", encoding="utf-8") as _f:
            _cfg = yaml.safe_load(_f) or {}
        if isinstance(_cfg, dict):
            return int(_cfg.get("server", {}).get("port", 7860))
    except Exception:  # noqa: BLE001
        pass
    try:
        import re
        with open(cfg_path, "r", encoding="utf-8") as _f:
            _txt = _f.read()
        m = re.search(r"^\s*port:\s*(\d+)\s*$", _txt, re.M)
        if m:
            return int(m.group(1))
    except Exception:  # noqa: BLE001
        pass
    return 7860


_ensure_config()
PORT = _read_port()
BASE_URL = "http://127.0.0.1:%d" % PORT
HEALTH_URL = BASE_URL + "/api/health"
START_TIMEOUT = 180          # 后端就绪最长等待（秒）
MANAGER_WINDOW_TITLE = "OA 智能运维 · 本地服务"

# 本地健康检查强制绕过系统代理（避免代理干扰 localhost 探测）
_OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))

_backend_proc = None
_closed = False
_instance_mutex = None


def log_tail(n=30):
    """读取桌面日志末尾 n 行，用于错误页展示。"""
    try:
        with open(LOG_FILE, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
        return "".join(lines[-n:])
    except Exception:  # noqa: BLE001
        return ""


def port_in_use(port):
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.settimeout(0.5)
            return s.connect_ex(("127.0.0.1", port)) == 0
    except Exception:  # noqa: BLE001
        return False


def health_status():
    """返回 /api/health 的 JSON 解析结果；失败返回 None。"""
    try:
        import json
        with _OPENER.open(HEALTH_URL, timeout=2) as r:
            if r.status == 200:
                return json.loads(r.read().decode("utf-8", errors="replace"))
    except Exception:  # noqa: BLE001
        pass
    return None


_UNSET = object()


def health_ok(status=_UNSET):
    """health 的 version/kb_state 校验，避免把其他监听 7860 的程序当成本服务。"""
    if status is _UNSET:
        status = health_status()
    return (
        isinstance(status, dict)
        and status.get("status") == "ok"
        and bool(status.get("version"))
        and status.get("kb_state") in ("loading", "ready", "unavailable")
    )


def service_ready(status=_UNSET) -> bool:
    """服务可用且知识库结束加载（ready 或明确 unavailable）后才自动打开工作台。"""
    if status is _UNSET:
        status = health_status()
    return health_ok(status) and status.get("kb_state") in ("ready", "unavailable")


class StartupCancelled(Exception):
    """用户在启动过程中取消。"""


def wait_for_service(
    timeout: float,
    interval: float = 0.5,
    probe=None,
    clock=None,
    sleep=None,
) -> bool:
    """轮询后端健康接口，只有服务真正可用时才返回 True。"""
    probe = probe or health_ok
    clock = clock or time.monotonic
    sleep = sleep or time.sleep
    deadline = clock() + max(0.0, float(timeout))
    while True:
        if _backend_proc is not None and _backend_proc.poll() is not None:
            raise RuntimeError("后端启动时已退出，请查看 data/backend.log。")
        if probe():
            return True
        if clock() >= deadline:
            return False
        sleep(interval)


def _backend_cmd():
    """后端子进程命令：打包=exe --backend；源码=python desktop_app.py --backend。"""
    if FROZEN:
        return [sys.executable, "--backend"]
    # 与快捷方式保持相同的解释器隔离，避免宿主 PYTHONPATH 覆盖项目依赖。
    python = sys.executable
    if "--project-backend" in sys.argv:
        python = os.path.join(APP_DIR, "env_new", "Scripts", "pythonw.exe")
        if not os.path.isfile(python):
            raise FileNotFoundError(f"未找到项目后端解释器：{python}")
    return [python, "-E", "-s", "-X", "utf8", os.path.abspath(__file__), "--backend"]


def start_backend(cancel_event=None) -> bool:
    """启动后端子进程；返回 True 表示本次新启动，False 表示复用已有健康服务。"""
    global _backend_proc
    if cancel_event is not None and cancel_event.is_set():
        raise StartupCancelled()
    if port_in_use(PORT):
        log.info("端口 %d 已有进程监听，等待服务就绪以便复用...", PORT)
        for _ in range(40):
            if cancel_event is not None and cancel_event.is_set():
                raise StartupCancelled()
            if health_ok():
                log.info("检测到服务已在运行 (端口 %s)，直接复用", PORT)
                return False
            time.sleep(0.5)
        raise RuntimeError("端口 %d 已被其他程序占用，无法启动本系统服务" % PORT)
    command = [*_backend_cmd(), "--parent-pipe"]
    log.info("启动后端子进程: %s", command)
    with open(os.path.join(APP_DIR, "data", "backend.log"), "ab", buffering=0) as stream:
        _backend_proc = subprocess.Popen(
            command,
            cwd=APP_DIR,
            env=dict(os.environ, PYTHONIOENCODING="utf-8"),
            stdin=subprocess.PIPE,
            stdout=stream,
            stderr=subprocess.STDOUT,
        )
    log.info("后端子进程已启动 (PID=%s)", _backend_proc.pid)
    return True


def _terminate_process_tree(proc) -> None:
    """仅在后端没有通过父管道退出时，结束本次启动的整个后端进程树。"""
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(proc.pid), "/T", "/F"],
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=15,
                check=False,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            return
        except (OSError, subprocess.SubprocessError) as exc:
            log.warning("taskkill 结束后端进程树失败: %s", exc)
    try:
        proc.terminate()
    except OSError as exc:
        log.warning("终止后端进程失败: %s", exc)


def _wait_port_released(timeout: float = 5.0, interval: float = 0.1) -> bool:
    deadline = time.monotonic() + timeout
    while port_in_use(PORT):
        if time.monotonic() >= deadline:
            return False
        time.sleep(interval)
    return True


def stop_backend(timeout: float = 8.0) -> bool:
    """先关闭父管道让后端自行优雅退出，超时才结束后端进程树，并确认端口释放。"""
    global _backend_proc
    proc = _backend_proc
    if proc is None:
        return True
    log.info("正在停止后端...")
    try:
        if proc.stdin is not None:
            try:
                proc.stdin.close()
            except OSError as exc:
                log.warning("关闭后端父管道时出错: %s", exc)
        try:
            proc.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            log.warning("后端未在 %.0f 秒内正常退出，结束本次启动的后端进程树", timeout)
            _terminate_process_tree(proc)
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                log.error("后端进程仍未退出 (PID=%s)", getattr(proc, "pid", "?"))
    except OSError as exc:
        log.warning("等待后端退出时出错: %s", exc)
    released = _wait_port_released()
    if released:
        _backend_proc = None
        log.info("后端已退出，端口 %d 已释放", PORT)
    else:
        log.error("后端已结束但端口 %d 仍被占用，请检查 data/backend.log", PORT)
    return released


def _isolated_edge() -> bool:
    return os.name == "nt" and "--isolated-edge" in sys.argv


def _open_isolated_edge(url: str) -> None:
    """仅使用 OA 的用户目录，避免请求被交给其他权限级别的个人浏览器实例。"""
    local = os.environ.get("LOCALAPPDATA")
    if not local or not os.path.isabs(local):
        raise OSError("未找到当前用户的本地应用目录")
    profile = os.path.join(local, "OAOpsAgent", "Edge-Desktop")
    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        base = os.environ.get(key)
        if not base or not os.path.isabs(base):
            continue
        edge = os.path.join(base, "Microsoft", "Edge", "Application", "msedge.exe")
        if os.path.isfile(edge):
            os.makedirs(profile, exist_ok=True)
            arguments = subprocess.list2cmdline([
                f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check", url,
            ])
            os.startfile(edge, arguments=arguments, cwd=os.path.dirname(edge))
            return
    raise FileNotFoundError("未找到 Microsoft Edge")


def open_workbench() -> bool:
    """返回是否成功提交打开请求。系统接受请求不代表页面已渲染。"""
    url = BASE_URL + "/"
    try:
        if _isolated_edge():
            _open_isolated_edge(url)
        elif os.name == "nt":
            os.startfile(url)  # type: ignore[attr-defined]
        else:
            import webbrowser

            if not webbrowser.open(url, new=2):
                return False
    except OSError:
        log.exception("无法请求浏览器打开 %s", url)
        return False
    log.info("已向%s提交工作台地址 %s", "OA 专用 Edge" if _isolated_edge() else "默认浏览器", url)
    return True


def _instance_mutex_name(port: int | None = None) -> str:
    return "Local\\OAOpsAgentDesktopManager-%d" % (PORT if port is None else port)


def acquire_instance_mutex(port: int | None = None) -> bool:
    """当前登录会话内只允许一个桌面服务管理窗口。"""
    global _instance_mutex
    if os.name != "nt":
        return True
    import ctypes
    from ctypes import wintypes

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
    kernel32.CreateMutexW.restype = wintypes.HANDLE
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL
    ctypes.set_last_error(0)
    handle = kernel32.CreateMutexW(None, False, _instance_mutex_name(port))
    if not handle:
        log.warning("无法创建单实例锁 (GetLastError=%s)，跳过单实例保护", ctypes.get_last_error())
        return True
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        kernel32.CloseHandle(handle)
        return False
    _instance_mutex = handle
    return True


def release_instance_mutex() -> None:
    global _instance_mutex
    if _instance_mutex is not None and os.name == "nt":
        import ctypes
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        kernel32.CloseHandle(_instance_mutex)
    _instance_mutex = None


def _find_manager_window() -> int:
    if os.name != "nt":
        return 0
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.FindWindowW.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR]
    user32.FindWindowW.restype = wintypes.HWND
    hwnd = user32.FindWindowW(None, MANAGER_WINDOW_TITLE)
    return int(hwnd or 0)


def activate_existing_manager() -> bool:
    """把已存在的小窗口从最小化恢复并带到前台。"""
    if os.name != "nt":
        return False
    hwnd = _find_manager_window()
    if not hwnd:
        return False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    user32.IsIconic.argtypes = [wintypes.HWND]
    user32.IsIconic.restype = wintypes.BOOL
    user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
    user32.ShowWindow.restype = wintypes.BOOL
    user32.SetForegroundWindow.argtypes = [wintypes.HWND]
    user32.SetForegroundWindow.restype = wintypes.BOOL
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)   # SW_RESTORE
    else:
        user32.ShowWindow(hwnd, 5)   # SW_SHOW
    user32.SetForegroundWindow(hwnd)
    return True


def claim_manager_instance(timeout: float = 10.0) -> str:
    """返回 acquired（本次获得锁）、activated（已有窗口被激活）或 timeout。"""
    deadline = time.monotonic() + timeout
    while True:
        if acquire_instance_mutex():
            return "acquired"
        if activate_existing_manager():
            return "activated"
        if time.monotonic() >= deadline:
            return "timeout"
        time.sleep(0.2)


class ServiceManagerUI:
    """本地服务管理小窗口。Tk 只在主线程操作，后台线程负责启动探测和退出。"""

    def __init__(
        self,
        root,
        *,
        start_service=None,
        stop_service=None,
        health_probe=None,
        browser_opener=None,
        timeout=START_TIMEOUT,
    ):
        self.root = root
        self._start_service = start_service or start_backend
        self._stop_service = stop_service or stop_backend
        self._health_probe = health_probe or health_status
        self._browser_opener = browser_opener or open_workbench
        self.timeout = timeout
        self._cancel_event = threading.Event()
        self._started_at = time.monotonic()
        self._state = "starting"
        self._owns_service = False
        self._observed_kb_state = None
        self._outcome = None
        self._stop_outcome = None
        self._build()
        threading.Thread(target=self._start_worker, daemon=True, name="oa-manager-start").start()
        self.root.after(100, self._poll)

    def _build(self):
        import tkinter as tk
        from tkinter import ttk

        bg = "#ffffff"
        root = self.root
        root.title(MANAGER_WINDOW_TITLE)
        root.configure(background=bg)
        root.resizable(False, False)
        icon = os.path.join(BUNDLE_DIR, "oa_agent.ico")
        if os.path.isfile(icon):
            try:
                root.iconbitmap(icon)
            except tk.TclError:
                log.warning("设置管理窗口图标失败", exc_info=True)
        style = ttk.Style(root)
        if "vista" in style.theme_names():
            style.theme_use("vista")
        style.configure("Manager.TButton", padding=(14, 5))

        body = tk.Frame(root, background=bg, padx=30, pady=24)
        body.pack(fill="both", expand=True)
        tk.Label(
            body, text="OA 智能运维 Agent", background=bg, foreground="#111827",
            font=("Microsoft YaHei UI", 15, "bold"),
        ).pack(anchor="w")
        tk.Label(
            body, text="本地服务工作台", background=bg, foreground="#6b7280",
            font=("Microsoft YaHei UI", 9),
        ).pack(anchor="w", pady=(2, 16))
        status_row = tk.Frame(body, background=bg)
        status_row.pack(fill="x")
        self.dot_label = tk.Label(
            status_row, text="●", background=bg, foreground="#d97706",
            font=("Microsoft YaHei UI", 12),
        )
        self.dot_label.pack(side="left")
        self.status_label = tk.Label(
            status_row, text="正在启动本地服务…", background=bg, foreground="#111827",
            font=("Microsoft YaHei UI", 11, "bold"), anchor="w",
        )
        self.status_label.pack(side="left", padx=(6, 0))
        self.detail_label = tk.Label(
            body, text="", background=bg, foreground="#4b5563", justify="left", anchor="w",
            wraplength=430, font=("Microsoft YaHei UI", 10),
        )
        self.detail_label.pack(anchor="w", fill="x", pady=(10, 12))
        self.progress = ttk.Progressbar(body, mode="indeterminate", length=430)
        self.progress.pack(fill="x", pady=(0, 14))
        self.button_bar = tk.Frame(body, background=bg)
        self.button_bar.pack(fill="x", pady=(4, 0))
        self.open_button = ttk.Button(
            self.button_bar, text="打开工作台", command=self._on_open_workbench, style="Manager.TButton",
        )
        self.minimize_button = ttk.Button(
            self.button_bar, text="最小化", command=self._minimize, style="Manager.TButton",
        )
        self.exit_button = ttk.Button(
            self.button_bar, text="取消启动", command=self._on_exit_button, style="Manager.TButton",
        )
        self.exit_button.pack(side="right")
        self.minimize_button.pack(side="right", padx=(0, 8))
        root.protocol("WM_DELETE_WINDOW", self._on_close)
        root.update_idletasks()
        width = root.winfo_reqwidth()
        height = root.winfo_reqheight()
        x = max(0, (root.winfo_screenwidth() - width) // 2)
        y = max(0, (root.winfo_screenheight() - height) // 2)
        root.geometry(f"+{x}+{y}")
        self.progress.start(12)
        self._show_starting()

    def _set_status(self, text, color):
        self.status_label.configure(text=text)
        self.dot_label.configure(foreground=color)

    def _show_starting(self):
        self._set_status("正在启动本地服务…", "#d97706")
        self.detail_label.configure(
            text="首次启动需要加载本地知识库，通常约 20–40 秒。\n"
                 "可以最小化此窗口；关闭窗口或点击「取消启动」会取消本次启动。"
        )
        self.minimize_button.configure(state="normal")
        self.exit_button.configure(text="取消启动", state="normal")

    def _show_running(self, browser_opened):
        self._state = "running"
        self.progress.stop()
        self.progress.pack_forget()
        self._set_status("本地服务运行中", "#16a34a")
        self.open_button.pack(side="left")
        self.minimize_button.configure(state="normal")
        self.exit_button.configure(
            text="退出服务" if self._owns_service else "关闭窗口", state="normal",
        )
        self._show_running_detail(browser_opened)

    def _show_running_detail(self, browser_opened):
        url = BASE_URL + "/"
        if self._owns_service:
            lifecycle = "服务正在后台运行，最小化本窗口不会停止服务。\n关闭本窗口或点击「退出服务」会停止本地服务。"
        else:
            lifecycle = "检测到本地服务已经在运行，本次直接复用，没有重复启动后台。\n关闭本窗口不会停止这个已有服务。"
        if browser_opened:
            browser = "OA 专用 Edge" if _isolated_edge() else "默认浏览器"
            lead = f"已请求{browser}打开工作台。如未显示，请点击「打开工作台」或访问下方地址。"
        else:
            lead = "本地服务已就绪，但自动打开浏览器失败，请点击「打开工作台」或手动访问下方地址。"
        self.detail_label.configure(text=f"{lead}\n{url}\n\n{lifecycle}")

    def _safe_open_browser(self) -> bool:
        try:
            return bool(self._browser_opener())
        except Exception:  # noqa: BLE001
            log.exception("打开工作台失败")
            return False

    def _on_open_workbench(self):
        if self._state != "running":
            return
        self._show_running_detail(self._safe_open_browser())

    def _minimize(self):
        if self._state != "closed":
            self.root.iconify()

    def _on_ready(self, status):
        elapsed = time.monotonic() - self._started_at
        log.info(
            "本地服务已就绪 (kb_state=%s, %.1f 秒)，请求打开工作台",
            (status or {}).get("kb_state"), elapsed,
        )
        opened = self._safe_open_browser()
        self._show_running(opened)

    def _start_worker(self):
        try:
            self._owns_service = bool(self._start_service(self._cancel_event))
            if self._cancel_event.is_set():
                self._outcome = ("cancelled", None)
                return
            deadline = time.monotonic() + self.timeout
            while True:
                if self._cancel_event.is_set():
                    self._outcome = ("cancelled", None)
                    return
                proc = _backend_proc
                if proc is not None and proc.poll() is not None:
                    raise RuntimeError("后端启动时已退出，请查看 data/backend.log。")
                status = self._health_probe()
                if status is not None:
                    self._observed_kb_state = status.get("kb_state") if isinstance(status, dict) else None
                    if service_ready(status):
                        self._outcome = ("ready", status)
                        return
                if time.monotonic() >= deadline:
                    self._outcome = ("timeout", None)
                    return
                time.sleep(0.25)
        except StartupCancelled:
            self._outcome = ("cancelled", None)
        except Exception as exc:  # noqa: BLE001
            log.exception("本地服务启动失败")
            if _backend_proc is not None:
                self._owns_service = True
            self._outcome = ("error", str(exc))

    def _show_start_failure(self, message):
        self._state = "failed"
        self.progress.stop()
        self.progress.pack_forget()
        self.open_button.pack_forget()
        self.minimize_button.pack_forget()
        self._set_status("启动失败", "#dc2626")
        self.detail_label.configure(text=f"{message}\n\n请查看 data/desktop.log 和 data/backend.log。")
        self.exit_button.configure(
            text="退出服务" if self._owns_service else "关闭窗口", state="normal",
        )
        log.error("%s", message)

    def _handle_start_outcome(self):
        kind, payload = self._outcome
        if kind == "ready":
            self._on_ready(payload)
        elif kind == "cancelled":
            self._begin_stop()
        elif kind == "timeout":
            self._show_start_failure(
                f"本地服务在 {int(self.timeout)} 秒内未完成启动。\n"
                "请稍后重新双击桌面快捷方式，或检查 data/backend.log。"
            )
        else:
            self._show_start_failure(f"本地服务启动失败：{payload}")

    def _cancel_startup(self):
        if self._state != "starting":
            return
        self._state = "cancelling"
        self._cancel_event.set()
        self._set_status("正在取消启动…", "#d97706")
        self.detail_label.configure(text="正在停止本次启动的本地服务并释放端口，请稍候…")
        self.minimize_button.configure(state="disabled")
        self.exit_button.configure(state="disabled")
        log.info("用户取消启动")

    def _show_stopping(self):
        self._set_status("正在停止本地服务…", "#d97706")
        self.detail_label.configure(text="正在安全关闭本地服务并释放端口，请稍候…")
        self.open_button.pack_forget()
        self.minimize_button.configure(state="disabled")
        self.exit_button.configure(state="disabled")
        if not self.progress.winfo_ismapped():
            self.progress.pack(fill="x", pady=(0, 14), before=self.button_bar)
        self.progress.start(12)

    def _stop_worker(self):
        try:
            if self._owns_service:
                result = self._stop_service()
                ok = result is not False
                error = None if ok else f"后端可能仍未退出，或端口 {PORT} 仍被占用。"
            else:
                ok, error = True, None
        except Exception as exc:  # noqa: BLE001
            log.exception("停止本地服务失败")
            ok, error = False, str(exc)
        self._stop_outcome = (ok, error)

    def _show_stop_failed(self, error):
        self.progress.stop()
        self.progress.pack_forget()
        self._set_status("停止服务未完成", "#dc2626")
        self.detail_label.configure(
            text=f"{error or '无法确认本地服务是否已退出。'}\n"
                 "请查看 data/desktop.log；可点击「重试退出」再次尝试。"
        )
        self.exit_button.configure(text="重试退出", state="normal")

    def _begin_stop(self):
        if self._state in ("stopping", "closed"):
            return
        self._state = "stopping"
        self._stop_outcome = None
        self._cancel_event.set()
        self._show_stopping()
        threading.Thread(target=self._stop_worker, daemon=True, name="oa-manager-stop").start()

    def _on_exit_button(self):
        if self._state == "starting":
            self._cancel_startup()
        elif self._state in ("running", "failed", "stop_failed"):
            self._begin_stop()

    def _on_close(self):
        if self._state == "starting":
            self._cancel_startup()
        elif self._state in ("running", "failed", "stop_failed"):
            self._begin_stop()

    def _poll(self):
        if self._state == "closed":
            return
        try:
            if self._state == "starting":
                if self._outcome is not None:
                    self._handle_start_outcome()
                else:
                    elapsed = int(time.monotonic() - self._started_at)
                    if self._observed_kb_state == "loading":
                        text = f"正在加载本地知识库…（已等待 {elapsed} 秒）"
                    else:
                        text = f"正在启动本地服务…（已等待 {elapsed} 秒）"
                    self.status_label.configure(text=text)
            elif self._state == "cancelling":
                if self._outcome is not None:
                    self._begin_stop()
            elif self._state == "stopping":
                if self._stop_outcome is not None:
                    ok, error = self._stop_outcome
                    if ok:
                        self._state = "closed"
                        log.info("本地服务已退出，桌面管理窗口关闭")
                        self.root.destroy()
                        return
                    self._state = "stop_failed"
                    self._show_stop_failed(error)
            if self._state != "closed":
                self.root.after(100, self._poll)
        except Exception:  # noqa: BLE001
            log.exception("服务管理窗口刷新失败")
            if self._state != "closed":
                self.root.after(500, self._poll)


def run_desktop_manager() -> int:
    """桌面入口：单实例 Tk 服务管理窗口 + 系统默认浏览器。"""
    claim = claim_manager_instance()
    if claim == "activated":
        log.info("已有本地服务管理窗口，已切换到前台，本次不启动第二个后台")
        return 0
    if claim != "acquired":
        log.warning("已有实例持有单实例锁，但未能找到管理窗口")
        show_error_message(
            "OA 智能运维已在运行，但未找到本地服务窗口。\n"
            "请稍候重试，或在任务栏查找「OA 智能运维 · 本地服务」。"
        )
        return 0
    try:
        try:
            import tkinter as tk
        except ImportError as exc:
            log.exception("无法导入 tkinter")
            show_error_message(f"无法创建本地服务窗口：{exc}")
            return 1
        try:
            root = tk.Tk()
        except tk.TclError as exc:
            log.exception("无法创建本地服务窗口")
            show_error_message(f"无法创建本地服务窗口：{exc}")
            return 1
        try:
            ServiceManagerUI(root)
            root.mainloop()
        finally:
            if _backend_proc is not None:
                log.warning("管理窗口退出时后端仍在运行，执行清理")
                try:
                    stop_backend()
                except Exception:  # noqa: BLE001
                    log.exception("清理本地服务失败")
        return 0
    finally:
        release_instance_mutex()


def _patch_window_icon():
    """在 WinForms 窗口创建时即设置 Form.Icon（任务栏按钮生成前生效）。"""
    try:
        from webview.platforms import winforms
        orig_init = winforms.BrowserView.BrowserForm.__init__

        def patched_init(self, window, cache_dir):
            orig_init(self, window, cache_dir)
            try:
                ico_path = os.path.join(BUNDLE_DIR, "oa_agent.ico")
                if os.path.exists(ico_path):
                    import clr
                    clr.AddReference("System.Drawing")
                    from System.Drawing import Icon
                    self.Icon = Icon(ico_path)
                    log.info("窗口创建时已设置图标: %s", ico_path)
            except Exception as e:  # noqa: BLE001
                log.warning("窗口创建时设置图标失败: %s", e)

        winforms.BrowserView.BrowserForm.__init__ = patched_init
        log.info("窗口图标补丁已安装")
    except Exception as e:  # noqa: BLE001
        log.warning("窗口图标补丁安装失败: %s", e)


def _set_window_icon(window):
    """设置窗口标题栏与任务栏图标（Win32 WM_SETICON，双保险）。"""
    try:
        import ctypes
        native = getattr(window, "native", None)
        if native is None:
            log.warning("窗口原生对象不可用，跳过图标设置")
            return
        ico_path = os.path.join(BUNDLE_DIR, "oa_agent.ico")
        if not os.path.exists(ico_path):
            log.warning("图标文件不存在: %s", ico_path)
            return
        hwnd = native.Handle.ToInt32()
        IMAGE_ICON = 1
        LR_LOADFROMFILE = 0x00000010
        hicon = ctypes.windll.user32.LoadImageW(
            None, ico_path, IMAGE_ICON, 0, 0, LR_LOADFROMFILE
        )
        if not hicon:
            log.warning("加载图标失败: %s", ico_path)
            return
        WM_SETICON = 0x0080
        ICON_SMALL = 0
        ICON_BIG = 1
        ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, hicon)    # 任务栏/Alt+Tab
        ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, hicon)  # 标题栏
        log.info("窗口图标已设置 (hwnd=%s)", hwnd)
    except Exception as e:  # noqa: BLE001
        log.warning("设置窗口图标失败: %s", e)


def splash_html():
    return """<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<style>
  * { margin:0; padding:0; box-sizing:border-box; }
  html,body { height:100%; }
  body {
    background: radial-gradient(1200px 600px at 50% -10%, #2a2447 0%, #0f1115 55%);
    color:#e5e7eb; font-family:"Segoe UI","Microsoft YaHei",sans-serif;
    display:flex; flex-direction:column; align-items:center; justify-content:center;
    user-select:none;
  }
  .logo { font-size:60px; line-height:1; margin-bottom:16px; }
  .title { font-size:22px; font-weight:600; letter-spacing:2px; margin-bottom:6px; }
  .sub { font-size:13px; color:#8b8fa3; margin-bottom:32px; }
  .spinner {
    width:44px; height:44px; border-radius:50%;
    border:4px solid rgba(255,255,255,.15);
    border-top-color:#6366f1; animation:spin 1s linear infinite;
  }
  @keyframes spin { to { transform:rotate(360deg); } }
  #status { margin-top:22px; font-size:14px; color:#a5a9bd; }
  #detail { margin-top:8px; font-size:12px; color:#6b7280; max-width:520px; text-align:center; line-height:1.6; }
</style>
</head>
<body>
  <div class="logo">&#128737;</div>
  <div class="title">OA 智能运维 Agent</div>
  <div class="sub">本地服务启动中 · v3.0.1 桌面版</div>
  <div class="spinner"></div>
  <div id="status">正在启动服务...</div>
  <div id="detail">首次启动需加载本地嵌入模型，约 20~40 秒，请稍候</div>
  <button id="skip" style="margin-top:26px;padding:8px 22px;border:1px solid #3b4156;border-radius:8px;background:transparent;color:#a5a9bd;font-size:13px;cursor:pointer;display:none;">跳过等待，直接进入</button>
  <script>
  setTimeout(function(){ document.getElementById('skip').style.display='block'; }, 8000);
  document.getElementById('skip').addEventListener('click', function(){ window._skipWait = true; });
  </script>
</body>
</html>"""


def error_html(msg):
    import html as _h
    body = _h.escape(msg).replace("\n", "<br>")
    return """<!doctype html>
<html lang="zh">
<head>
<meta charset="utf-8">
<style>
  * { margin:0; padding:0; box-sizing:border-box; }
  html,body { height:100%; }
  body {
    background:#0f1115; color:#e5e7eb;
    font-family:"Segoe UI","Microsoft YaHei",sans-serif;
    display:flex; align-items:center; justify-content:center; padding:40px;
  }
  .card { max-width:720px; width:100%; background:#1a1d26; border:1px solid #2c3140;
          border-radius:12px; padding:28px; }
  h2 { color:#f87171; font-size:18px; margin-bottom:14px; }
  .msg { font-size:13px; line-height:1.7; color:#a5a9bd; white-space:pre-wrap; word-break:break-all; }
</style>
</head>
<body>
  <div class="card">
    <h2>&#9888; 启动失败</h2>
    <div class="msg">%s</div>
  </div>
</body>
</html>""" % body


def _wait_set_window_icon(window):
    """等待窗口原生对象就绪后设置图标（最多 20s）。"""
    for _ in range(40):
        if getattr(window, "native", None) is not None:
            break
        time.sleep(0.5)
    _set_window_icon(window)


def bootstrap(window):
    """webview.start 启动后在线程中运行：拉起后端并等待就绪。"""
    _wait_set_window_icon(window)
    if FROZEN and not os.path.isdir(EXTERNAL_APP_DIR):
        log.error("缺少外置代码目录 app/（应位于 exe 同目录）")
        window.load_html(error_html(
            "缺少外置代码目录 app/（应位于 exe 同目录）。\n\n"
            "请重新解压/安装完整的 OA运维Agent 目录（不要只拷贝单个 exe 文件）。"
        ))
        return
    t0 = time.time()
    try:
        start_backend()
    except Exception as e:  # noqa: BLE001
        log.error("启动失败: %s", e)
        window.load_html(error_html("启动失败：%s\n\n请查看 data/desktop.log" % e))
        return

    while not _closed and time.time() - t0 < START_TIMEOUT:
        try:
            if window.evaluate_js("window._skipWait === true"):
                log.info("用户选择跳过等待，载入主界面（引擎后台继续预热）")
                window.load_url(BASE_URL + "/")
                return
        except Exception:  # noqa: BLE001
            pass
        st = health_status()
        if st and st.get("kb_state") in ("ready", "unavailable"):
            log.info("服务就绪 (kb_state=%s, %.1fs)，载入主界面", st.get("kb_state"), time.time() - t0)
            window.load_url(BASE_URL + "/")
            return
        waited = int(time.time() - t0)
        # 启动画面实时状态：模型加载中 / 等待服务启动
        if st and st.get("kb_state") == "loading":
            detail = "正在加载本地嵌入模型…（首次启动约 20~40 秒）"
        else:
            detail = "正在等待后端服务启动…"
        try:
            js = ("document.getElementById('status').textContent = '正在启动服务… 已等待 %d 秒';"
                  "document.getElementById('detail').textContent = '%s';" % (waited, detail))
            window.evaluate_js(js)
        except Exception:  # noqa: BLE001
            pass
        time.sleep(0.5)

    if not _closed:
        msg = (
            "服务启动超时（> %d 秒）。\n\n请检查：\n"
            "  1) data/desktop.log 中的报错信息\n"
            "  2) 端口 %d 是否被其他程序占用\n\n"
            "最近日志：\n%s" % (START_TIMEOUT, PORT, log_tail(25))
        )
        log.error("服务启动超时")
        window.load_html(error_html(msg))


def on_closed():
    global _closed
    _closed = True
    log.info("窗口已关闭")


def show_error_message(message: str) -> None:
    """无 GUI 依赖的错误提示（启动失败时至少给用户明确反馈）。"""
    log.error("%s", message)
    if os.name != "nt":
        return
    try:
        import ctypes
        ctypes.windll.user32.MessageBoxW(
            None,
            str(message),
            "OA运维Agent 启动失败",
            0x10,
        )
    except Exception:  # noqa: BLE001
        pass


def main_webview():
    import webview

    _patch_window_icon()  # 窗口创建时即设置任务栏图标

    window = webview.create_window(
        "OA运维智能Agent",
        html=splash_html(),
        width=1280,
        height=820,
        min_size=(1024, 700),
        background_color="#0f1115",
    )
    try:
        window.events.closed += on_closed
    except Exception:  # noqa: BLE001
        pass

    try:
        webview.start(
            func=bootstrap,
            args=(window,),
            debug=False,
            private_mode=False,
            storage_path=os.path.join(APP_DIR, "data", "webview_profile"),
        )
    except Exception as e:  # noqa: BLE001
        log.error("webview 启动异常: %s", e)
        stop_backend()
        return run_desktop_manager()
    finally:
        stop_backend()
        log.info("桌面版已退出")
    return 0


def main():
    engine = os.environ.get("OA_DESKTOP_ENGINE", "browser").strip().lower()
    if engine == "webview":
        return main_webview()
    if "--shared-edge" in sys.argv:
        log.info("已忽略旧版 --shared-edge 参数；当前使用系统默认浏览器 + 本地服务窗口")
    return run_desktop_manager()


def parent_pipe_open(fd: int) -> bool:
    """Windows 上阻塞读取标准输入会让部分原生库的初始化一直等待。"""
    import _winapi
    import msvcrt

    try:
        _winapi.PeekNamedPipe(msvcrt.get_osfhandle(fd), 0)
    except BrokenPipeError:
        return False
    return True


def _configure_backend_temp():
    """Keep native Chroma migration scratch files on the portable data volume."""
    if not FROZEN:
        return
    import tempfile

    root = os.environ.get("OA_DATA_DIR") or os.path.join(APP_DIR, "data")
    scratch = os.path.abspath(os.path.join(root, "runtime-tmp"))
    os.makedirs(scratch, exist_ok=True)
    with tempfile.TemporaryFile(dir=scratch):
        pass
    os.environ.update(TEMP=scratch, TMP=scratch, TMPDIR=scratch)
    tempfile.tempdir = None


def run_backend_server():
    """后端子进程模式：仅运行 uvicorn 服务（无 GUI）。"""
    log.info("后端模式启动 (port=%d)...", PORT)
    if FROZEN and not os.path.isdir(EXTERNAL_APP_DIR):
        log.error("缺少外置代码目录 app/（应位于 exe 同目录），请勿删除或移动该文件夹")
        sys.exit(1)
    _configure_backend_temp()
    import uvicorn
    from ui.server import app as fastapi_app
    server = uvicorn.Server(uvicorn.Config(
        fastapi_app, host="127.0.0.1", port=PORT, log_level="info", timeout_graceful_shutdown=3,
    ))
    if "--parent-pipe" in sys.argv:
        def watch_parent():
            # pythonw 的虚拟环境启动器可能还会派生实际的 Python 进程。
            # 关闭管道让运行 uvicorn 的进程自行退出，保留独立 --backend 的用法。
            try:
                if os.name == "nt":
                    while parent_pipe_open(sys.stdin.fileno()):
                        time.sleep(0.4)
                else:
                    sys.stdin.read(1)
            finally:
                server.should_exit = True

        threading.Thread(target=watch_parent, daemon=True, name="desktop-parent").start()
    server.run()


if __name__ == "__main__":
    if "--backend" in sys.argv:
        try:
            run_backend_server()
        except Exception as e:  # noqa: BLE001
            log.error("后端进程异常退出: %s", e)
            raise
    else:
        sys.exit(main())
