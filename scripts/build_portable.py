"""Build a new portable directory without touching an installed copy or its data."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def build_environment(work: Path) -> dict[str, str]:
    """PyInstaller imports application modules in child processes during analysis."""
    work = work.resolve()
    state, temp = work / "isolated-data", work / "tmp"
    state.mkdir()
    temp.mkdir()
    return dict(
        os.environ, PYINSTALLER_CONFIG_DIR=str(work / "cache"),
        OA_DATA_DIR=str(state), OA_ENABLE_BACKGROUND_STARTUP="0", OA_CONFIG_READONLY="1",
        OA_LLM_API_KEY="", OA_SSH_PASSWORD="", OA_AUTH_PASSWORD="",
        OA_CUSTOMER="", OA_PROJECT="", OA_ENVIRONMENT="",
        HF_HUB_OFFLINE="1", TRANSFORMERS_OFFLINE="1", ANONYMIZED_TELEMETRY="False",
        TEMP=str(temp), TMP=str(temp),
    )


def verify_tk_runtime(bundle: Path) -> None:
    """The Windows manager needs both the Tk extension and Tcl/Tk bootstrap files."""
    internal = bundle / "_internal"
    for name in ("_tkinter.pyd", "_tcl_data/init.tcl", "_tk_data/tk.tcl"):
        path = internal / name
        if not path.is_file() or not path.stat().st_size:
            raise RuntimeError(f"Missing desktop manager dependency: {path}")


def main() -> None:
    label = datetime.now().strftime("preview-%Y%m%d-%H%M%S-%f")
    dist, work = ROOT / "dist" / label, ROOT / "build" / label
    dist.mkdir(parents=True, exist_ok=False)
    work.mkdir(parents=True, exist_ok=False)
    print(f"Output: {dist}", flush=True)
    env = build_environment(work)
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "oa_agent.spec", "--log-level", "WARN",
         "--distpath", str(dist), "--workpath", str(work)],
        check=True, cwd=ROOT, env=env,
    )
    bundle = dist / "OA运维Agent"
    exe = bundle / "OA运维Agent.exe"
    private_files = any(p.name.lower() in {".env", "ops-v2.sqlite3", "nodes.jsonl", "edges.jsonl", "oa_ops.db", "oa_ops.db-wal", "oa_ops.db-shm"}
                        for p in bundle.rglob("*"))
    if not exe.is_file() or not exe.stat().st_size or private_files:
        raise RuntimeError("Missing executable or unexpected private configuration")
    verify_tk_runtime(bundle)
    external = bundle / "app"
    external.mkdir()
    ignore = shutil.ignore_patterns("__pycache__", "*.pyc", ".env", "*.log")
    for package in ("ui", "agents", "utils", "knowledge_graph"):
        shutil.copytree(ROOT / package, external / package, ignore=ignore)
    shutil.copy2(ROOT / "main.py", external / "main.py")
    with exe.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(f"Verified: {exe}\nSHA256: {digest}")


if __name__ == "__main__":
    main()
