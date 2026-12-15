"""Build hooks must never initialize the operator's configured database."""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

from scripts import build_portable
from scripts.build_portable import ROOT, build_environment
from utils.config import config


def test_portable_manager_requires_tk_extension_and_startup_scripts(tmp_path: Path) -> None:
    internal = tmp_path / "_internal"
    for name in ("_tkinter.pyd", "_tcl_data/init.tcl", "_tk_data/tk.tcl"):
        path = internal / name
        with pytest.raises(RuntimeError, match=path.name):
            build_portable.verify_tk_runtime(tmp_path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"test")
    build_portable.verify_tk_runtime(tmp_path)


def test_default_config_loads_with_plain_yaml_and_expansion(monkeypatch) -> None:
    raw = (ROOT / "config.yaml").read_text(encoding="utf-8")
    monkeypatch.setenv("OA_EMAIL_TO", "ops+checks@example.invalid")
    literal = yaml.safe_load(raw)
    resolved = config._parse(raw)
    assert isinstance(literal, dict) and isinstance(resolved, dict)
    server = resolved["server"]
    assert isinstance(server, dict)
    assert literal["server"]["port"] == server["port"]
    assert "ops+checks@example.invalid" in str(resolved)
    assert resolved == config._parse(raw.replace('["${OA_EMAIL_TO:admin@example.com}"]',
                                                 '[${OA_EMAIL_TO:admin@example.com}]'))


def test_child_import_uses_workspace_local_state(tmp_path: Path, monkeypatch) -> None:
    original = tmp_path / "original"
    monkeypatch.setenv("OA_DATA_DIR", str(original))
    work = tmp_path / "build"
    work.mkdir()
    env = build_environment(work)
    assert os.environ["OA_DATA_DIR"] == str(original)
    assert env["OA_ENABLE_BACKGROUND_STARTUP"] == "0"
    assert Path(env["TMP"]).parent == work
    subprocess.run(
        [sys.executable, "-c", "from utils.database import db; assert db.is_ready(); db.close_all()"],
        check=True, cwd=ROOT, env=env, timeout=25,
    )
    assert (work / "isolated-data" / "oa_ops.db").is_file()
    assert not original.exists()
