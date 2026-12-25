"""Export a new application tree. Never patch an installation in place."""
from __future__ import annotations

import argparse
import shutil
import stat
import subprocess
import sys
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Do not ship the operator's YAML, dotenv, local accounts or customer settings.
LOCAL_DEFAULTS = """\
server: {host: 127.0.0.1, port: 7860}
inspection: {mode: local}
auth: {enabled: true, bypass_loopback: true}
llm:
  provider: ollama
  ollama: {base_url: 'http://127.0.0.1:11434/v1', model: 'qwen3:8b', api_key: ollama}
embedding: {model_name: paraphrase-multilingual-MiniLM-L12-v2, device: cpu}
knowledge_base:
  agentic_rag: {enabled: true, fast_definitions: true, max_reasoning_steps: 5}
  kg: {enabled: true, semantic: true, graph_search: true}
  retrieval:
    hybrid_enabled: true
    final_top_k: 5
    thresholds:
      min_dense_similarity: 0.89
      min_bm25_score: 10.25
      joint_dense_similarity: 0.60
      joint_bm25_score: 7.75
"""


def _check_path(path: Path) -> None:
    info = path.lstat()
    if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
        raise ValueError(f"Refusing linked path: {path}")


def export(root: Path, dest: Path, mode: str, *, approved: set[Path] | None = None) -> None:
    if mode not in {"update", "offline"}:
        raise ValueError(mode)
    dest.mkdir(exist_ok=False)
    app = dest / ("app" if mode == "update" else "oa-ops-agent")
    paths = [Path("main.py")]
    for folder, extensions in [
        ("agents", {".py"}), ("knowledge_graph", {".py"}), ("utils", {".py"}), ("ui", {".py"}),
        ("ui/static", {".js", ".css", ".svg", ".png", ".woff2"}), ("ui/templates", {".html"}),
    ]:
        directory = root / folder
        _check_path(directory)
        matches = []
        for src in directory.rglob("*"):
            rel = src.relative_to(root)
            if "__pycache__" in rel.parts or any(part.startswith(".") for part in rel.parts):
                continue
            _check_path(src)
            if src.is_file() and src.suffix in extensions:
                if approved is not None and rel not in approved:
                    raise ValueError(f"Unreviewed runtime file: {rel}")
                matches.append(rel)
        if not matches:
            raise ValueError(f"Missing runtime files in {folder}")
        paths.extend(matches)
    if mode == "offline":
        _check_path(root / "scripts")
        paths.extend([Path("requirements.txt"), Path("scripts/run_full.bat")])
    for rel in paths:
        if approved is not None and rel not in approved:
            raise ValueError(f"Unreviewed runtime file: {rel}")
        _check_path(root / rel)
        (app / rel).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(root / rel, app / rel)
    if mode == "offline":
        (app / "config.yaml").write_text(LOCAL_DEFAULTS, encoding="utf8")


def reviewed_files(root: Path) -> set[Path]:
    tracked = subprocess.check_output(["git", "ls-files", "-z"], cwd=root)
    approved = {Path(p.decode("utf8")) for p in tracked.split(b"\0") if p}
    # The local GPU warm-up module may still be pending its first commit.
    approved.add(Path("utils/ollama_runtime.py"))
    for rel in approved:
        if rel.parts[0] in {"ui", "agents", "knowledge_graph", "utils"} and not (root / rel).is_file():
            raise ValueError(f"Missing tracked file: {rel}")
    return approved


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=["update", "offline"])
    args = parser.parse_args()
    dist = ROOT / "dist"
    dist.mkdir(exist_ok=True)
    _check_path(dist)
    name = args.mode + datetime.now().strftime("-%Y%m%d-%H%M%S-%f")
    staging = dist / (name + ".partial")
    export(ROOT, staging, args.mode, approved=reviewed_files(ROOT))
    if args.mode == "offline":
        app = staging / "oa-ops-agent"
        wheels = staging / "wheels"
        subprocess.run([
            sys.executable, "-m", "pip", "wheel", "--wheel-dir", str(wheels), "-r", str(app / "requirements.txt"),
        ], check=True)
        (staging / "README.txt").write_text(
            "Use the same Windows architecture and Python version as the build machine.\n"
            "cd oa-ops-agent\npython -m venv env_new\n"
            "env_new\\Scripts\\python.exe -m pip install --no-index --find-links ..\\wheels -r requirements.txt\n"
            "scripts\\run_full.bat\n"
            "Install Ollama and provision Qwen3:8b and embedding weights separately before offline Q&A.\n",
            encoding="utf8",
        )
    output = staging.rename(dist / name)
    print(f"Exported: {output}")


if __name__ == "__main__":
    main()
