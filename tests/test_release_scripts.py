"""Exercise exports against synthetic sources only. Never launch a production service."""

import os
import stat
import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]


def test_entry_points_never_replace_an_install_or_kill_an_unrelated_service():
    scripts = {p.stem: p.read_text("utf-8").lower() for p in (ROOT / "scripts").glob("*.bat")}
    for body in scripts.values():
        for command in ("taskkill", "rd /s", "rmdir /s", "robocopy", "xcopy", "e:\\yunweiagent", "--trusted-host"):
            assert command not in body
    assert "build_portable.py" in scripts["打包绿色版"]
    assert "export_release.py update" in scripts["更新绿色版代码"]
    assert "export_release.py offline" in scripts["打包离线部署包"]
    assert "desktop_app.py" in scripts["启动"]
    assert "main.py" in scripts["run_full"]


@pytest.mark.parametrize("mode", ["offline", "update"])
def test_export_new_directory_with_only_runtime_files(tmp_path: Path, mode: str):
    from scripts.export_release import export

    root = tmp_path / "test space"
    sources = [
        "main.py", "agents/a.py", "ui/server.py", "ui/static/workspace.js", "ui/templates/index.html",
        "knowledge_graph/store.py", "utils/ollama_runtime.py", "requirements.txt", "scripts/run_full.bat",
    ]
    private = [
        ".env", "config.yaml", "data/oa_ops.db", "docs/交接文档.txt", "ui/private.log",
        "ui/static/.env", "ui/static/tmp.db", "utils/__pycache__/unused.pyc", "dist/old/data/test.db",
    ]
    for name in sources + private:
        path = root / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text("private" if name in private else "ok", encoding="utf8")
    dest = tmp_path / "new"
    export(root, dest, mode)
    app = dest / ("app" if mode == "update" else "oa-ops-agent")
    for name in sources[:-2]:
        assert (app / name).read_text("utf8") == "ok"
    assert all(p.read_bytes() != b"private" for p in dest.rglob("*") if p.is_file())
    if mode == "offline":
        assert yaml.safe_load((app / "config.yaml").read_text("utf8"))["server"]["host"] == "127.0.0.1"
        assert (app / "scripts/run_full.bat").is_file()
    else:
        assert not (app / "config.yaml").exists()
    with pytest.raises(FileExistsError):
        export(root, dest, mode)
    assert (root / "dist/old/data/test.db").read_text("utf8") == "private"


@pytest.mark.skipif(os.name != "nt", reason="Windows batch wrappers")
@pytest.mark.parametrize("name", [
    "启动", "启动桌面版", "run_full", "setup_ollama", "打包绿色版", "更新绿色版代码", "打包离线部署包",
])
def test_batch_help_works_from_another_directory(tmp_path: Path, name: str):
    result = subprocess.run(
        ["cmd.exe", "/d", "/c", str(ROOT / "scripts" / f"{name}.bat"), "/?"],
        cwd=tmp_path, capture_output=True, timeout=10,
    )
    assert result.returncode == 0 and b"Usage:" in result.stdout


@pytest.mark.parametrize("extra_name", ["agents/local_notes.py", "ui/static/local.png", "ui/templates/local.html"])
def test_export_rejects_unreviewed_sources(tmp_path: Path, extra_name: str):
    from scripts.export_release import export

    for name in ["agents", "knowledge_graph", "ui/templates", "ui/static", "utils"]:
        (tmp_path / name).mkdir(parents=True)
    for path in ["main.py", "agents/a.py", "knowledge_graph/store.py", "ui/server.py", "utils/f.py",
                 "ui/static/x.js", "ui/templates/x.html"]:
        (tmp_path / path).write_text("ok")
    allowed = {p.relative_to(tmp_path) for p in tmp_path.rglob("*") if p.is_file()}
    extra = tmp_path / extra_name
    extra.write_text("private")
    with pytest.raises(ValueError, match="local"):
        export(tmp_path, tmp_path / "out", "update", approved=allowed)


def test_export_rejects_junctions(monkeypatch):
    from scripts.export_release import _check_path

    attrs = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
    monkeypatch.setattr(Path, "lstat", lambda self: attrs)
    with pytest.raises(ValueError, match="linked"):
        _check_path(Path("linked"))


@pytest.mark.parametrize("missing", ["main.py", "scripts/run_full.bat", "requirements.txt"])
def test_non_package_sources_must_also_be_reviewed(tmp_path: Path, missing: str):
    from scripts.export_release import export

    names = ["main.py", "scripts/run_full.bat", "requirements.txt", "agents/x.py", "knowledge_graph/x.py",
             "utils/x.py", "ui/x.py", "ui/templates/index.html", "ui/static/x.js"]
    for name in names:
        (tmp_path / name).parent.mkdir(exist_ok=True, parents=True)
        (tmp_path / name).write_text("test")
    with pytest.raises(ValueError, match="Unreviewed"):
        export(tmp_path, tmp_path / "new", "offline", approved={Path(n) for n in names if n != missing})


def test_portable_uses_only_reviewed_resources():
    spec = (ROOT / "oa_agent.spec").read_text("utf8")
    assert "OA_BUILD_ASSETS" in spec
    assert '("ui/static", "ui/static")' not in spec
    assert "copytree(" not in (ROOT / "scripts/build_portable.py").read_text("utf8")
