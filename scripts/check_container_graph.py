"""Run via python - inside the core image, with no model or network."""
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from knowledge_graph.builder import Builder
from knowledge_graph.extractor import Extractor
from knowledge_graph.store import Store


def main():
    with TemporaryDirectory() as directory:
        doc = SimpleNamespace(
            metadata={"source": "test.md", "file_hash": "demo", "chunk_index": 0},
            page_content="审批系统依赖Redis。磁盘满导致写入失败，该结论不正确。",
        )
        Builder(Store(directory), Extractor()).build([doc])
        store = Store(directory)
        if store.get_stats()["relations"] != {"DEPENDS_ON": 1} or not store.search_nodes("Redis"):
            raise RuntimeError("Unexpected graph after reopening image fixture")
        print("Graph build, evidence filtering and reopen passed")


if __name__ == "__main__":
    main()
