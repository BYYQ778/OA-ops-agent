from types import SimpleNamespace

import pytest


@pytest.fixture
def runtime(monkeypatch):
    from utils import ollama_runtime as rt

    monkeypatch.setattr(rt, "_has_nvidia", lambda: True)
    return rt


def test_warmup_checks_selected_model_and_keeps_it_loaded(runtime):
    calls = []

    def request(url, body=None, timeout=2):
        calls.append((url, body))
        if url.endswith("/api/ps"):
            return {"models": [{"name": "other", "size": 30, "size_vram": 0},
                               {"name": "qwen3:8b", "size": 100, "size_vram": 100}]}
        return {"done": True}

    kind, _ = runtime.warmup("http://127.0.0.1:11434", "qwen3:8b", request=request)
    assert kind == "gpu"
    assert calls[0] == ("http://127.0.0.1:11434/api/generate",
                        {"model": "qwen3:8b", "stream": False, "keep_alive": "15m"})
    assert calls[1][0].endswith("/api/ps")
    assert calls[2][0].endswith("/v1/chat/completions")
    assert calls[2][1]["max_tokens"] == 1
    assert calls[2][1]["reasoning_effort"] == "none"
    assert calls[2][1]["messages"] == [{"role": "user", "content": "OK"}]


@pytest.mark.parametrize("size,vram,expected", [(100, 0, "cpu"), (100, 55, "mixed"),
                                                 (100, 100, "gpu"), (0, 0, "unknown")])
def test_classify_allocation(runtime, size, vram, expected):
    assert runtime.device({"size": size, "size_vram": vram}) == expected


@pytest.mark.parametrize("url", ["https://remote.example/v1", "http://localhost.other/v1",
                                 "http://127.0.0.1:11434/proxy/v1", "http://user@localhost/v1"])
def test_never_autostart_nonlocal_or_proxy(runtime, url, monkeypatch):
    monkeypatch.setattr(runtime, "_ready", lambda *_: pytest.fail("network"))
    assert not runtime.ensure(url, "qwen3:8b")


def test_never_restart_an_existing_server(runtime, monkeypatch):
    monkeypatch.setattr(runtime, "_ready", lambda *_: True)
    monkeypatch.setattr(runtime, "warmup", lambda *_: ("cpu", True))
    monkeypatch.setattr(runtime, "_start", lambda *_: pytest.fail("external server"))
    assert runtime.ensure("http://localhost:11434/v1", "qwen3:8b")


@pytest.mark.parametrize("result,retries", [(("cpu", True), 1), (("cpu", False), 0),
                                            (("gpu", True), 0), (("mixed", True), 0)])
def test_only_retry_own_exclusive_cpu_once(runtime, monkeypatch, result, retries):
    processes = []
    stopped = []

    def launch(root):
        p = SimpleNamespace(poll=lambda: None, terminate=lambda: stopped.append(1),
                            wait=lambda timeout: 0)
        processes.append(p)
        return p

    monkeypatch.setattr(runtime, "_ready", lambda *_: False)
    monkeypatch.setattr(runtime, "_start", launch)
    monkeypatch.setattr(runtime, "_wait_ready", lambda *_: True)
    monkeypatch.setattr(runtime, "warmup", lambda *_: result)
    monkeypatch.setattr(runtime, "_unload", lambda *_: True)
    assert runtime.ensure("http://localhost:11434/v1", "qwen3:8b")
    assert len(processes) == retries + 1
    assert len(stopped) == retries


def test_unavailable_model_does_not_block_kb(runtime, monkeypatch):
    monkeypatch.setattr(runtime, "_ready", lambda *_: True)
    def failed(*args):
        raise TimeoutError()
    monkeypatch.setattr(runtime, "warmup", failed)
    assert runtime.ensure("http://localhost:11434/v1", "missing")


def test_verify_preload_before_publishing_agent(monkeypatch):
    from ui import server

    observed = []
    worker = SimpleNamespace(join=lambda timeout: observed.append(server._kb_agent))
    monkeypatch.setattr(server, "_ollama_worker", worker, raising=False)
    monkeypatch.setattr(server, "_kb_generation", 0)
    monkeypatch.setattr(server, "_kb_init_generation", None)
    monkeypatch.setattr(server, "_kb_agent", None)
    monkeypatch.setattr(server, "_kb_state", {"state": "loading", "error": None})
    agent = object()
    monkeypatch.setattr(server, "_build_kb_agent", lambda: (agent, None))
    assert server.get_kb_agent() is agent
    assert observed == [None]


def test_windows_gpu_discovery_uses_writable_child_temp(runtime, tmp_path, monkeypatch):
    import os
    from pathlib import Path

    monkeypatch.setenv("OA_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("OA_LLM_API_KEY", "test-value")
    monkeypatch.setenv("OLLAMA_MODELS", "local-models")
    old = os.environ.get("TEMP")
    env = runtime._child_env("http://127.0.0.1:21578")
    assert Path(env["TMP"]) == tmp_path / "runtime-tmp" / "ollama"
    assert env["TMP"] == env["TMPDIR"] == env["TEMP"]
    assert Path(env["TMP"]).is_dir()
    assert env["OLLAMA_HOST"] == "127.0.0.1:21578"
    assert env["OLLAMA_MODELS"] == "local-models"
    assert "OA_LLM_API_KEY" not in env
    assert os.environ.get("TEMP") == old
