from pathlib import Path

import pytest

from evals import runner
from scripts import build_portable


@pytest.mark.parametrize("name", [
    ".env", "config/.env.local", "x/oa_ops.db-wal", "app/ops-v2.sqlite3", "data/chroma.sqlite3",
    "app/logs/client.log", "data/nodes.jsonl", "app/edges.jsonl", "private.key", "LOCAL.PEM",
])
def test_reject_private_path(tmp_path: Path, name: str):
    from scripts.check_artifacts import is_private, verify_bundle

    assert is_private(name)
    file = tmp_path / name
    file.parent.mkdir(parents=True, exist_ok=True)
    file.touch()
    with pytest.raises(RuntimeError, match="private"):
        verify_bundle(tmp_path)


def test_tracked_scope():
    from scripts.check_artifacts import forbidden_tracked

    assert forbidden_tracked([".env.example", "config.yaml", "data/sample_logs/sample_oa_error.log"]) == []
    for name in ("data/uploads/a.txt", "dist/agent.exe", "data/deployments/a/config.json", "data/sample_logs/a.log"):
        assert forbidden_tracked([name]) == [name]


def test_public_ca_exception_is_narrow(tmp_path: Path):
    from scripts.check_artifacts import verify_bundle

    ca = tmp_path / "_internal/certifi/cacert.pem"
    ca.parent.mkdir(parents=True)
    ca.write_bytes(b"-----BEGIN CERTIFICATE-----")
    verify_bundle(tmp_path)
    ca.write_bytes(b"-----BEGIN PRIVATE KEY-----")
    with pytest.raises(RuntimeError, match="private"):
        verify_bundle(tmp_path)


def test_final_copy_is_checked(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(build_portable, "ROOT", tmp_path)

    def fake_build(*args, **kwargs):
        bundle = next((tmp_path / "dist").iterdir()) / "OA运维Agent"
        bundle.mkdir()
        (bundle / "OA运维Agent.exe").write_bytes(b"stub")
        for path in ("_tkinter.pyd", "_tcl_data/init.tcl", "_tk_data/tk.tcl"):
            file = bundle / "_internal" / path
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(b"stub")

    monkeypatch.setattr(build_portable.subprocess, "run", fake_build)
    for directory in ("ui", "agents", "utils", "knowledge_graph"):
        (tmp_path / directory).mkdir()
    (tmp_path / "main.py").touch()
    (tmp_path / "ui" / "oa_ops.db").touch()
    with pytest.raises(RuntimeError, match="private"):
        build_portable.main()


@pytest.mark.parametrize("name", ["index", "output", "legacy", "hybrid", "latest", "default", "default_data"])
def test_evaluation_stops_before_read_or_write(tmp_path: Path, monkeypatch, name: str):
    index = tmp_path / "index"
    report = tmp_path / "reports/run.json"
    paths = {
        "index": index, "output": report.parent, "legacy": index / "legacy", "hybrid": index / "hybrid",
        "latest": report.parent / "latest.json", "default": tmp_path / "evals/results",
    }
    monkeypatch.setenv("OA_DATA_DIR", str(paths.get(name, tmp_path / "private")))
    if name == "default_data":
        index = Path(runner.__file__).resolve().parents[1] / "data" / "nested"
    with pytest.raises(ValueError, match="data directory"):
        runner.run_evaluation(dataset_path=tmp_path / "missing", corpus_dir=tmp_path,
                              index_dir=index, out_path=None if name == "default" else report)
    assert not list(tmp_path.iterdir())
