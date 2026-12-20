import os
import subprocess
import threading
import time
from types import SimpleNamespace

import pytest

import desktop_app


def _healthy(kb_state: str = "ready") -> dict:
    return {"status": "ok", "version": "3.0.1", "kb_state": kb_state}


def test_portable_temp_follows_data_and_is_writable(monkeypatch, tmp_path):
    import tempfile

    monkeypatch.setattr(desktop_app, "FROZEN", True)
    monkeypatch.setenv("OA_DATA_DIR", str(tmp_path))
    for key in ("TEMP", "TMP", "TMPDIR"):
        monkeypatch.setenv(key, "unusable")
    monkeypatch.setattr(tempfile, "tempdir", "cached")
    desktop_app._configure_backend_temp()
    path = tmp_path / "runtime-tmp"
    assert all(os.environ[k] == str(path) for k in ("TEMP", "TMP", "TMPDIR"))
    with tempfile.NamedTemporaryFile() as f:
        assert os.path.dirname(f.name) == str(path)


def test_source_backend_ignores_injected_pythonpath(monkeypatch) -> None:
    monkeypatch.setattr(desktop_app, "FROZEN", False)
    command = desktop_app._backend_cmd()
    assert command[1:5] == ["-E", "-s", "-X", "utf8"]
    assert command[-1] == "--backend"


def test_frozen_backend_keeps_executable_entry(monkeypatch) -> None:
    monkeypatch.setattr(desktop_app, "FROZEN", True)
    assert desktop_app._backend_cmd() == [desktop_app.sys.executable, "--backend"]


def test_shortcut_uses_project_backend_even_with_system_python(monkeypatch, tmp_path) -> None:
    monkeypatch.setattr(desktop_app, "FROZEN", False)
    monkeypatch.setattr(desktop_app, "APP_DIR", str(tmp_path))
    monkeypatch.setattr(desktop_app.sys, "argv", ["desktop_app.py", "--project-backend", "--isolated-edge"])
    pythonw = tmp_path / "env_new" / "Scripts" / "pythonw.exe"
    with pytest.raises(FileNotFoundError, match="env_new"):
        desktop_app._backend_cmd()
    pythonw.parent.mkdir(parents=True)
    pythonw.touch()
    command = desktop_app._backend_cmd()
    assert command[:5] == [str(pythonw), "-E", "-s", "-X", "utf8"]
    assert command[-1] == "--backend"
    assert "--isolated-edge" not in command


def test_health_rejects_unrelated_listener_and_accepts_kb_states() -> None:
    assert not desktop_app.health_ok({"status": "ok"})
    assert not desktop_app.health_ok({"status": "ok", "version": "3.0.1", "kb_state": "unknown"})
    for state in ("loading", "ready", "unavailable"):
        assert desktop_app.health_ok(_healthy(state))


def test_service_ready_waits_until_knowledge_base_finishes_loading() -> None:
    assert not desktop_app.service_ready(_healthy("loading"))
    assert desktop_app.service_ready(_healthy("ready"))
    assert desktop_app.service_ready(_healthy("unavailable"))
    assert not desktop_app.service_ready({"status": "ok"})


def test_wait_for_service_retries_until_probe_succeeds() -> None:
    probes = iter([False, False, True])
    clocks = iter([0.0, 0.2, 0.4])

    assert desktop_app.wait_for_service(
        timeout=1.0,
        interval=0.1,
        probe=lambda: next(probes),
        clock=lambda: next(clocks),
        sleep=lambda _seconds: None,
    )


def test_wait_stops_if_owned_backend_exits(monkeypatch) -> None:
    monkeypatch.setattr(desktop_app, "_backend_proc", SimpleNamespace(poll=lambda: 1))
    with pytest.raises(RuntimeError, match="backend.log"):
        desktop_app.wait_for_service(timeout=0, probe=lambda: False)


def test_start_backend_reuses_healthy_service_without_spawning_another(monkeypatch) -> None:
    events: list[str] = []
    monkeypatch.setattr(desktop_app, "_backend_proc", None)
    monkeypatch.setattr(desktop_app, "port_in_use", lambda _port: True)
    monkeypatch.setattr(desktop_app, "health_ok", lambda: True)
    monkeypatch.setattr(desktop_app.subprocess, "Popen", lambda *a, **k: events.append("popen"))

    assert desktop_app.start_backend() is False
    assert events == []


def test_start_backend_rejects_unrelated_listener(monkeypatch) -> None:
    monkeypatch.setattr(desktop_app, "_backend_proc", None)
    monkeypatch.setattr(desktop_app, "port_in_use", lambda _port: True)
    monkeypatch.setattr(desktop_app, "health_ok", lambda: False)
    monkeypatch.setattr(desktop_app.time, "sleep", lambda _seconds: None)

    with pytest.raises(RuntimeError, match="占用"):
        desktop_app.start_backend()


def test_start_backend_honours_cancel_event_before_spawning(monkeypatch) -> None:
    monkeypatch.setattr(desktop_app, "_backend_proc", None)
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(desktop_app.StartupCancelled):
        desktop_app.start_backend(cancel)


def test_stop_requests_clean_exit_before_terminating(monkeypatch) -> None:
    events: list[str] = []
    process = SimpleNamespace(
        stdin=SimpleNamespace(close=lambda: events.append("close")),
        wait=lambda timeout: events.append("wait"),
        terminate=lambda: events.append("terminate"),
        pid=1234,
    )
    monkeypatch.setattr(desktop_app, "_backend_proc", process)
    monkeypatch.setattr(desktop_app, "_wait_port_released", lambda: True)

    assert desktop_app.stop_backend() is True
    assert events == ["close", "wait"]
    assert desktop_app._backend_proc is None


def test_stop_timeout_terminates_owned_tree_then_waits(monkeypatch) -> None:
    events: list[object] = []
    waits = 0

    def wait(timeout):
        nonlocal waits
        waits += 1
        events.append("wait")
        if waits == 1:
            raise subprocess.TimeoutExpired("python", timeout)

    process = SimpleNamespace(
        stdin=SimpleNamespace(close=lambda: events.append("close")),
        wait=wait,
        terminate=lambda: events.append("terminate"),
        pid=4321,
    )
    monkeypatch.setattr(desktop_app, "_backend_proc", process)
    monkeypatch.setattr(
        desktop_app, "_terminate_process_tree", lambda proc: events.append(("kill", proc.pid))
    )
    monkeypatch.setattr(desktop_app, "_wait_port_released", lambda: True)

    assert desktop_app.stop_backend(timeout=0.01) is True
    assert events == ["close", "wait", ("kill", 4321), "wait"]
    assert desktop_app._backend_proc is None


def test_stop_keeps_process_reference_when_port_still_in_use(monkeypatch) -> None:
    process = SimpleNamespace(
        stdin=SimpleNamespace(close=lambda: None),
        wait=lambda timeout: None,
        terminate=lambda: None,
        pid=5678,
    )
    monkeypatch.setattr(desktop_app, "_backend_proc", process)
    monkeypatch.setattr(desktop_app, "_wait_port_released", lambda: False)

    assert desktop_app.stop_backend() is False
    assert desktop_app._backend_proc is process

    monkeypatch.setattr(desktop_app, "_wait_port_released", lambda: True)
    assert desktop_app.stop_backend() is True
    assert desktop_app._backend_proc is None


def test_stop_without_owned_backend_is_noop(monkeypatch) -> None:
    monkeypatch.setattr(desktop_app, "_backend_proc", None)
    assert desktop_app.stop_backend() is True


@pytest.mark.skipif(os.name != "nt", reason="Windows default-browser registration")
def test_open_workbench_uses_system_default_browser_without_app_mode(monkeypatch) -> None:
    opened: list[str] = []
    monkeypatch.setattr(desktop_app.os, "startfile", opened.append, raising=False)

    assert desktop_app.open_workbench() is True
    assert opened == [desktop_app.BASE_URL + "/"]


@pytest.mark.skipif(os.name != "nt", reason="Windows Edge installation")
def test_isolated_edge_keeps_profile_separate_and_does_not_use_app_mode(monkeypatch, tmp_path) -> None:
    local = tmp_path / "Local Data"
    edge = tmp_path / "Microsoft" / "Edge" / "Application" / "msedge.exe"
    edge.parent.mkdir(parents=True)
    edge.touch()
    monkeypatch.setenv("ProgramFiles(x86)", str(tmp_path))
    monkeypatch.setenv("LOCALAPPDATA", str(local))
    monkeypatch.setattr(desktop_app.sys, "argv", ["desktop_app.py", "--isolated-edge"])
    calls = []
    monkeypatch.setattr(os, "startfile", lambda path, **kw: calls.append((path, kw)))
    assert desktop_app.open_workbench()
    profile = local / "OAOpsAgent" / "Edge-Desktop"
    assert calls == [(str(edge), {
        "arguments": subprocess.list2cmdline([
            f"--user-data-dir={profile}", "--no-first-run", "--no-default-browser-check",
            desktop_app.BASE_URL + "/",
        ]),
        "cwd": str(edge.parent),
    })]


@pytest.mark.skipif(os.name != "nt", reason="Windows Edge installation")
def test_isolated_edge_does_not_open_personal_profile_when_unavailable(monkeypatch, tmp_path) -> None:
    for key in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
        monkeypatch.setenv(key, str(tmp_path))
    monkeypatch.setattr(desktop_app.sys, "argv", ["desktop_app.py", "--isolated-edge"])
    monkeypatch.setattr(os, "startfile", lambda *a, **kw: pytest.fail("unexpected browser launch"))
    assert desktop_app.open_workbench() is False


@pytest.mark.skipif(os.name != "nt", reason="Windows default-browser registration")
def test_open_workbench_reports_startfile_failure(monkeypatch) -> None:
    def fail(_url):
        raise OSError("no default browser")

    monkeypatch.setattr(desktop_app.os, "startfile", fail, raising=False)
    assert desktop_app.open_workbench() is False


@pytest.mark.skipif(os.name != "nt", reason="Windows named mutex")
def test_single_instance_mutex_blocks_second_owner_and_releases(monkeypatch) -> None:
    desktop_app.release_instance_mutex()
    unique_port = 50000 + os.getpid() % 10000
    try:
        assert desktop_app.acquire_instance_mutex(unique_port) is True
        assert desktop_app.acquire_instance_mutex(unique_port) is False
        desktop_app.release_instance_mutex()
        assert desktop_app.acquire_instance_mutex(unique_port) is True
    finally:
        desktop_app.release_instance_mutex()


def test_claim_manager_instance_activates_existing_window(monkeypatch) -> None:
    calls: list[str] = []
    monkeypatch.setattr(
        desktop_app, "acquire_instance_mutex", lambda: calls.append("acquire") or False
    )
    monkeypatch.setattr(
        desktop_app, "activate_existing_manager", lambda: calls.append("activate") or True
    )

    assert desktop_app.claim_manager_instance(timeout=1) == "activated"
    assert calls == ["acquire", "activate"]


@pytest.mark.skipif(os.name != "nt", reason="Windows anonymous pipe")
def test_parent_pipe_does_not_hold_a_blocking_read() -> None:
    read_fd, write_fd = os.pipe()
    with os.fdopen(read_fd, "rb") as reader, os.fdopen(write_fd, "wb") as writer:
        assert desktop_app.parent_pipe_open(reader.fileno())
        writer.close()
        assert not desktop_app.parent_pipe_open(reader.fileno())


@pytest.fixture(scope="module")
def tk_desktop():
    # Keep one Tcl interpreter alive. Reinitializing Tk in the same Windows
    # process can fail with an invalid handle after the first manager closes.
    tk = pytest.importorskip("tkinter")
    try:
        root = tk.Tk()
    except tk.TclError as exc:
        pytest.skip(f"Tk is not available on this desktop: {exc}")
    root.withdraw()
    try:
        yield root
    finally:
        root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="Windows Tk desktop window smoke test")
def test_manager_window_opens_browser_after_ready_and_exit_stops_owned_backend(tk_desktop) -> None:
    import tkinter as tk

    root = tk.Toplevel(tk_desktop)
    root.withdraw()
    events: list[str] = []
    try:
        app = desktop_app.ServiceManagerUI(
            root,
            start_service=lambda _cancel: events.append("start") or True,
            stop_service=lambda: events.append("stop") or True,
            health_probe=lambda: _healthy("ready"),
            browser_opener=lambda: events.append("browser") or True,
            timeout=5,
        )
        assert app.status_label.cget("text") == "正在启动本地服务…"
        assert app.exit_button.cget("text") == "取消启动"

        deadline = time.monotonic() + 5
        while app._state != "running" and time.monotonic() < deadline:
            try:
                root.update()
            except tk.TclError:
                break
            time.sleep(0.02)
        assert app._state == "running"
        assert events == ["start", "browser"]
        assert app.open_button.winfo_manager() == "pack"
        assert app.minimize_button.cget("text") == "最小化"
        assert app.exit_button.cget("text") == "退出服务"
        assert app.open_button.cget("text") == "打开工作台"

        app._on_exit_button()
        deadline = time.monotonic() + 5
        while app._state != "closed" and time.monotonic() < deadline:
            try:
                root.update()
            except tk.TclError:
                break
            time.sleep(0.02)
        assert app._state == "closed"
        assert events == ["start", "browser", "stop"]
    finally:
        if root.winfo_exists():
            root.destroy()


@pytest.mark.skipif(os.name != "nt", reason="Windows Tk desktop window smoke test")
def test_manager_window_cancel_during_startup_stops_backend_without_browser(tk_desktop) -> None:
    import tkinter as tk

    root = tk.Toplevel(tk_desktop)
    root.withdraw()
    events: list[str] = []

    def slow_start(_cancel):
        events.append("start")
        time.sleep(0.15)
        return True

    try:
        app = desktop_app.ServiceManagerUI(
            root,
            start_service=slow_start,
            stop_service=lambda: events.append("stop") or True,
            health_probe=lambda: None,
            browser_opener=lambda: events.append("browser") or "opened",
            timeout=5,
        )
        app._on_exit_button()
        deadline = time.monotonic() + 5
        while app._state != "closed" and time.monotonic() < deadline:
            try:
                root.update()
            except tk.TclError:
                break
            time.sleep(0.02)
        assert app._state == "closed"
        assert events == ["start", "stop"]
    finally:
        if root.winfo_exists():
            root.destroy()
