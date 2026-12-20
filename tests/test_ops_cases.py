from collections import Counter
from pathlib import Path
from types import SimpleNamespace

from knowledge_graph.builder import Builder
from knowledge_graph.extractor import Extractor
from knowledge_graph.store import Store


def test_maintenance_cases_are_grounded_and_reversible(tmp_path):
    source = Path(__file__).resolve().parents[1] / "docs" / "项目运维故障案例.md"
    text = source.read_text(encoding="utf8")
    docs = [SimpleNamespace(page_content=section, metadata=dict(source=source.name, file_hash="cases", chunk_index=i))
            for i, section in enumerate(text.split("## ")[1:])]
    store = Store(tmp_path)
    builder = Builder(store, Extractor())
    assert builder.build(docs) == 7
    assert builder.build(docs) == 0
    edges = Store(tmp_path).overview()["edges"]
    assert Counter(row["relation"] for row in edges) == {"MAY_CAUSE": 7, "DIAGNOSED_BY": 7, "RESOLVED_BY": 7}
    for edge in edges:
        assert edge["evidence"][0]["quote"] in text
        if edge["relation"] == "MAY_CAUSE":
            assert {e["relation"] for e in edges if e["source_id"] == edge["source_id"]} == {
                "MAY_CAUSE", "DIAGNOSED_BY", "RESOLVED_BY"
            }
    builder.remove_document(source.name)
    assert not store.graph
