import json
from pathlib import Path
from types import SimpleNamespace

from agents.incident_agent import analyze_incident
from agents.incident_rules import CAUSE_CATALOG
from knowledge_graph.builder import Builder
from knowledge_graph.extractor import Extractor
from knowledge_graph.schema import CAUSE_TERMS
from knowledge_graph.store import Store


def build(path):
    store = Store(path)
    doc = SimpleNamespace(
        page_content="磁盘空间不足可能导致写入失败。磁盘空间不足的排查方式是检查磁盘空间。",
        metadata=dict(source="a", file_hash="a", chunk_index=1),
    )
    Builder(store, Extractor()).build([doc])
    return store


def test_reference_cannot_confirm_cause(tmp_path):
    store = build(tmp_path)
    text = "No space left on device"
    report = analyze_incident(log_text=text, graph_store=store)
    assert not report.root_cause and report.meta["graph_hints"][0]["uid"] == "a#1"
    assert len(report.evidence) == 1
    bad = SimpleNamespace(related=lambda *a, **kw: 1 / 0)
    assert analyze_incident(log_text=text, graph_store=bad).meta["graph_error"] == "ZeroDivisionError"


def test_existing_incidents_and_all_cause_types(tmp_path):
    store = build(tmp_path)
    cases = Path(__file__).resolve().parents[1] / "evals/cases/incidents_v1.jsonl"
    for line in cases.read_text(encoding="utf8").splitlines():
        case = json.loads(line)
        data = {k: case[k] for k in ["log_text", "alerts", "inspection_results", "service", "host"] if k in case}
        before = analyze_incident(**data)
        after = analyze_incident(**data, graph_store=store)
        assert (before.status, before.confidence) == (after.status, after.confidence)
        assert getattr(before.root_cause, "cause_id", None) == getattr(after.root_cause, "cause_id", None)
    from knowledge_graph.diagnosis import graph_hints

    for cid in CAUSE_CATALOG:
        term = CAUSE_TERMS[cid][0]
        row = dict(
            subject=term,
            object="检查指标",
            source_id=cid,
            target_id="check",
            relation="DIAGNOSED_BY",
            label="排查方式",
            evidence=[dict(uid="u", source="s", quote=f"{term}的排查方式是检查指标")],
        )
        fake = SimpleNamespace(related=lambda *a, **k: [row, row])
        assert len(graph_hints(fake, [cid])) == 1
