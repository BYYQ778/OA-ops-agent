"""Rebuild from a COPY of the Chroma directory. Never opens production Chroma."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace

from .builder import Builder
from .extractor import Extractor
from .store import Store


def main():
    from importlib import import_module

    chromadb = import_module("chromadb")
    from langchain_openai import ChatOpenAI
    from pydantic import SecretStr

    parser = argparse.ArgumentParser()
    parser.add_argument("--snapshot", type=Path, required=True, help="备份目录，含 chroma_db")
    parser.add_argument("--output", type=Path, required=True, help="独立图谱目录，先复制旧版 JSONL")
    parser.add_argument("--rules-only", action="store_true")
    parser.add_argument("--port", type=int, default=11434)
    parser.add_argument("--model", default="qwen3:8b")
    args = parser.parse_args()
    src = args.snapshot.resolve() / "chroma_db"
    if (
        not (src / "chroma.sqlite3").is_file()
        or src == (Path(__file__).resolve().parents[1] / "data/chroma_db").resolve()
    ):
        parser.error("请提供独立 Chroma 副本")
    collection = chromadb.PersistentClient(path=str(src)).get_collection("oa_knowledge_base")
    data = collection.get(include=["documents", "metadatas"])
    docs = [
        SimpleNamespace(page_content=s, metadata=m) for s, m in zip(data["documents"], data["metadatas"], strict=True)
    ]
    docs.sort(key=lambda d: (d.metadata["file_hash"], d.metadata["chunk_index"]))
    if len(docs) != collection.count() or not docs:
        raise ValueError("empty or incomplete snapshot")
    model = (
        None
        if args.rules_only
        else ChatOpenAI(
            model=args.model,
            base_url=f"http://127.0.0.1:{args.port}/v1",
            api_key=SecretStr("local"),
            temperature=0,
            timeout=180,
            max_retries=0,
            max_completion_tokens=1550,
        )
    )
    from utils.config import DEPLOYMENT
    store = Store(args.output, deployment=DEPLOYMENT)
    Builder(store, Extractor(model)).build(docs, lambda i, n: print(f"{i}/{n}", flush=True))
    print(json.dumps(store.get_stats(), ensure_ascii=False))
    if store.get_stats()["chunks"] != len(docs):
        raise RuntimeError("unexpected documents in output directory")


if __name__ == "__main__":
    main()
