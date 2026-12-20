"""Exercise a fresh Windows portable backend with a disposable data directory."""

import os
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from contextlib import closing

import httpx
import yaml


def verify_database(data):
    """Verify the clean fixture on disk, after the packaged backend has exited."""
    assert (data / "runtime-tmp").is_dir()
    path = (data / "chroma_db/chroma.sqlite3").resolve(strict=True)
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)
        assert db.execute("SELECT count(*) FROM migrations").fetchone()[0] > 0
        assert db.execute("SELECT count(*) FROM embeddings").fetchone() == (1,)


def check(bundle, out):
    target = Path(tempfile.mkdtemp(prefix="graph-check-", dir=out))
    print("isolated test:", target, flush=True)
    # Copy the exe and app, share only the immutable packaged dependencies on the same volume.
    exe = target / "OA运维Agent.exe"
    shutil.copyfile(bundle / exe.name, exe)
    shutil.copytree(bundle / "app", target / "app")
    shutil.copytree(bundle / "_internal", target / "_internal", copy_function=os.link)
    config = yaml.safe_load((bundle / "_internal/config.yaml").read_text(encoding="utf8"))
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    config["server"]["port"] = port
    config["knowledge_base"]["kg"]["extraction"] = "rules"
    (target / "config.yaml").write_text(yaml.safe_dump(config, allow_unicode=True), encoding="utf8")
    env = dict(
        os.environ,
        OA_DATA_DIR=str(target / "data"),
        OA_ENABLE_BACKGROUND_STARTUP="0",
        OA_AUTH_BYPASS_LOOPBACK="1",
        HF_HUB_OFFLINE="1",
        TRANSFORMERS_OFFLINE="1",
        ANONYMIZED_TELEMETRY="False",
        OA_LLM_API_KEY="",
        OA_AUTH_PASSWORD="",
        OA_CUSTOMER="", OA_PROJECT="", OA_ENVIRONMENT="",
    )
    proc = subprocess.Popen(
        [str(exe), "--backend", "--parent-pipe"],
        cwd=target,
        env=env,
        stdin=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", trust_env=False, timeout=170) as client:
            for _ in range(150):
                if proc.poll() is not None:
                    raise RuntimeError("backend stopped")
                try:
                    health = client.get("/api/health", timeout=1)
                    if health.is_success:
                        print("health", health.status_code, flush=True)
                        break
                except httpx.HTTPError:
                    pass
                time.sleep(1)
            else:
                raise TimeoutError("no health response")
            resp = client.post(
                "/api/kb/import", files={"file": ("sample.txt", "报表服务依赖Redis。".encode(), "text/plain")}
            )
            print("import", resp.status_code, resp.text[:250], flush=True)
            resp.raise_for_status()
            assert "文档导入成功" in resp.json()["result"], resp.text[:250]
            assert client.get("/api/ready").json()["kb_state"] == "ready"
            stats = client.get("/api/kg/stats").json()
            assert stats.get("relations") == {"DEPENDS_ON": 1}, stats
            result = client.post("/api/kg/explore", data={"node_id": "*", "mode": "topology"}).json()["subgraph"]
            assert result["edges"][0]["evidence"][0]["quote"] == "报表服务依赖Redis"
            print("verified", stats["total_nodes"], stats["total_edges"], flush=True)
    finally:
        if proc.stdin:
            proc.stdin.close()
        try:
            proc.wait(timeout=18)
        except subprocess.TimeoutExpired:
            proc.terminate()
            proc.wait(timeout=10)
        print("backend exit", proc.returncode)
    assert proc.returncode == 0
    verify_database(target / "data")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(), Path(sys.argv[2]).resolve())
