"""Build a new portable directory without touching an installed copy or its data."""
from __future__ import annotations

import hashlib
import os
import shutil
import subprocess
import sys
from datetime import datetime
from pathlib import Path

if __package__:
    from .check_artifacts import verify_bundle
    from .export_release import export, reviewed_files
else:
    from check_artifacts import verify_bundle
    from export_release import export, reviewed_files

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
    for package in ("ui", "agents", "utils", "knowledge_graph"):
        verify_bundle(ROOT / package)
    source = work / "runtime"
    export(ROOT, source, "update", approved=reviewed_files(ROOT))
    env["OA_BUILD_ASSETS"] = str(source / "app" / "ui")
    subprocess.run(
        [sys.executable, "-m", "PyInstaller", "oa_agent.spec", "--log-level", "WARN",
         "--distpath", str(dist), "--workpath", str(work)],
        check=True, cwd=ROOT, env=env,
    )
    bundle = dist / "OA运维Agent"
    exe = bundle / "OA运维Agent.exe"
    if not exe.is_file() or not exe.stat().st_size:
        raise RuntimeError("Missing executable")
    verify_tk_runtime(bundle)
    external = bundle / "app"
    shutil.move(source / "app", external)
    verify_bundle(bundle)
    with exe.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    print(f"Verified: {exe}\nSHA256: {digest}")


if __name__ == "__main__":
    main()
