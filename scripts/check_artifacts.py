"""Reject private runtime files in Git and in the assembled portable application."""
from __future__ import annotations

import subprocess
from collections.abc import Iterable
from pathlib import Path

SAMPLES = {
    "data/sample_logs/sample_nginx_error.log",
    "data/sample_logs/sample_oa_error.log",
    "data/sample_docs/OA系统部署架构说明.txt",
    "data/sample_docs/OA系统运维手册.txt",
}
CA_FILES = {"_internal/certifi/cacert.pem", "_internal/grpc/_cython/_credentials/roots.pem"}


def is_private(path: str) -> bool:
    name = path.replace("\\", "/").rsplit("/", 1)[-1].casefold()
    return (
        name in {".env", "nodes.jsonl", "edges.jsonl", "id_rsa", "id_ed25519"}
        or (name.startswith(".env.") and name != ".env.example")
        or name.removesuffix("-wal").removesuffix("-shm").removesuffix("-journal").endswith(
            (".db", ".sqlite", ".sqlite3")
        )
        or name.endswith((".log", ".key", ".pem", ".p12", ".pfx"))
    )


def forbidden_tracked(paths: Iterable[str]) -> list[str]:
    return [
        path for path in paths if path not in SAMPLES and (
            is_private(path) or path.casefold().startswith(("data/", "dist/", "dist-", "build/", ".venv/", "env_new/"))
        )
    ]


def verify_bundle(bundle: Path) -> None:
    for file in bundle.rglob("*"):
        path = file.relative_to(bundle).as_posix()
        if file.is_file() and is_private(path):
            if path in CA_FILES and b"PRIVATE KEY" not in file.read_bytes():
                continue
            raise RuntimeError(f"Unexpected private file in portable build: {path}")


def main() -> None:
    names = subprocess.check_output(
        ["git", "ls-files", "-z"], cwd=Path(__file__).resolve().parents[1]
    ).split(b"\0")
    blocked = forbidden_tracked(name.decode("utf-8", errors="surrogateescape") for name in names if name)
    if blocked:
        raise SystemExit(f"Unexpected tracked files: {blocked!r}")


if __name__ == "__main__":
    main()
