"""Run the container probe with only the core Dockerfile's local COPY sources."""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_graph_in_core_image_sources(tmp_path):
    core = (ROOT / "Dockerfile").read_text("utf8").split("FROM core AS runtime")[0]
    for line in core.splitlines():
        if not line.startswith("COPY ") or "--from=" in line:
            continue
        *sources, target = line.split()[1:]
        for name in sources:
            src = ROOT / name
            if src.is_dir():
                shutil.copytree(src, tmp_path / target, ignore=shutil.ignore_patterns("__pycache__"))
            else:
                shutil.copyfile(src, tmp_path / target / src.name)
    probe = (ROOT / "scripts/check_container_graph.py").read_bytes()
    subprocess.run([sys.executable, "-E", "-s", "-X", "utf8", "-"], input=probe, cwd=tmp_path, check=True, timeout=45)
