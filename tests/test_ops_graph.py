import pytest
from pydantic import ValidationError

from agents.incident_rules import CAUSE_CATALOG
from knowledge_graph.schema import CAUSE_TERMS, KINDS, RELATIONS, Fact


def sample(**changes):
    return dict(
        {
            "subject": "OA",
            "subject_type": "SYSTEM",
            "relation": "DEPENDS_ON",
            "object": "MySQL",
            "object_type": "DATABASE",
            "evidence": "OA依赖MySQL",
        },
        **changes,
    )


def test_domain():
    assert len(KINDS) == 12 and len(RELATIONS) == 14
    assert set(CAUSE_TERMS) == set(CAUSE_CATALOG)
    assert all(a and b and (a | b) <= KINDS for _, a, b in RELATIONS.values())
    assert Fact.model_validate(sample()).scope == "document"


@pytest.mark.parametrize(
    "changes",
    [
        {"relation": "CO_OCCURS"},
        {"relation": "OTHER"},
        {"subject_type": "CAUSE"},
        {"object": "OA"},
        {"confidence": 1.1},
        {"scope": "observed"},
    ],
)
def test_invalid(changes):
    with pytest.raises(ValidationError):
        Fact.model_validate(sample(**changes))


from knowledge_graph.extractor import Extractor, canonical, family, validate_rows


def test_evidence_gate():
    for text in ("OA不依赖MySQL", "如果OA依赖MySQL", "已经排除OA依赖MySQL", "没有该内容", "OA依赖MySQL？"):
        assert not validate_rows([sample()], text).facts
    assert not validate_rows(
        [sample(confidence=0.3), sample(relation="CONNECTS_TO"), sample(subject="MySQL", object="OA")], "OA依赖MySQL"
    ).facts
    assert len(validate_rows([sample(), sample()], "OA依赖MySQL").facts) == 1
    assert canonical("MySQL数据库") == family("MySQL 8.0") == "mysql"
    assert canonical("mysql8") != canonical("mysql")


def test_extractor_retry():
    from types import SimpleNamespace
    import json

    calls = iter(["bad", json.dumps({"facts": [sample()]})])
    llm = SimpleNamespace(invoke=lambda msgs: SimpleNamespace(content=next(calls)))
    assert Extractor(llm).extract("OA依赖MySQL。业务服务使用缓存。").facts[0].relation == "DEPENDS_ON"
    assert next(calls, None) is None


def test_all_relation_shapes_and_tool_call():
    from types import SimpleNamespace
    from evals.ops_facts import SAMPLES

    for text, *gold in SAMPLES:
        if not gold:
            continue
        a, t, r, b, u = gold
        row = sample(subject=a, subject_type=t, relation=r, object=b, object_type=u, evidence=text)
        result = SimpleNamespace(tool_calls=[{"args": {"facts": [row]}}])
        bound = SimpleNamespace(invoke=lambda msgs: result)
        model = SimpleNamespace(bind_tools=lambda *a, **kw: bound)
        facts = Extractor(model, "openai").extract(text + "系统需要缓存。").facts
        assert len(facts) == 1
        assert (facts[0].subject, facts[0].object, facts[0].relation) == (a, b, r)


def test_rules_and_non_operational_text():
    for text in ["如果OA依赖MySQL，重新评估。", "排除磁盘满导致故障。", "Redis和Oracle。", "排序算法依赖数组。"]:
        assert Extractor().extract(text).facts == []
    assert Extractor().extract("磁盘写满会直接导致应用无法写日志。").facts[0].subject == "磁盘写满"
    assert not validate_rows([sample(evidence="OA依赖MySQL")], "不能断言OA依赖MySQL。").facts


def test_group_cannot_move_citations():
    from knowledge_graph.extractor import extract_group

    a, b, c = extract_group(Extractor(), ["OA依赖MySQL。", "互不相干。", "已排除OA依赖MySQL。"])
    assert len(a.facts) == 1 and not b.facts and not c.facts


def test_normalize_service_and_classify_failures():
    row = sample(subject="门户服务", evidence="门户服务依赖MySQL")
    assert validate_rows([row], row["evidence"]).facts[0].subject_type == "SERVICE"
    assert not validate_rows([sample(object="数据库")], "OA依赖MySQL").facts
    assert not validate_rows([sample()], "密码=abc OA依赖MySQL").facts
    for text in ["OA不再依赖MySQL", "已排除磁盘空间不足导致写入失败", "如果OA依赖MySQL"]:
        assert not Extractor().extract(text).facts


from knowledge_graph.store import Store
from knowledge_graph.builder import Builder, as_chunk
from types import SimpleNamespace


def doc(name="a", text="OA依赖MySQL。", index=1):
    return SimpleNamespace(
        page_content=text,
        metadata=dict(
            file_hash=name, source=name, chunk_index=index, section="运行", page=4, chunk_uid=f"{name}:{index}",
            customer="demo", project="oa", environment="test",
        ),
    )


def test_store_shared_delete_and_restart(tmp_path):
    store = Store(tmp_path)
    build = Builder(store, Extractor())
    assert build.build([doc(), doc("b")]) == 2
    assert build.build([doc(), doc("b")]) == 0
    edge = list(store.graph.edges(data=True))[0][2]
    assert edge["weight"] == 2 and edge["evidence"][0]["page"] == 4
    build.remove_document("a")
    store = Store(tmp_path)
    edge = list(store.graph.edges(data=True))[0][2]
    assert edge["sources"] == ["b"] and edge["weight"] == 1
    assert store.search_nodes("mysql数据库")[0]["frequency"] == 1
    store.clear()
    assert not len(Store(tmp_path).graph)


def test_rollback_resume(tmp_path):
    store = Store(tmp_path)
    build = Builder(store, Extractor())

    def stop(*args):
        raise RuntimeError()

    with pytest.raises(RuntimeError):
        build.build([doc(), doc("b")], stop)
    assert not len(store.graph)
    with pytest.raises(ValueError):
        store.publish([as_chunk(doc()), as_chunk(doc("b"))])
    assert not len(Store(tmp_path).graph)
    assert build.build([doc(), doc("b")]) == 1
    assert len(store.graph) == 2
    build.build([doc(text="OA依赖Oracle。")])
    assert store.search_nodes("MySQL")[0]["sources"] == ["b"]


def test_parallel_and_legacy(tmp_path):
    from utils.kg_store import KGStore

    old = KGStore(str(tmp_path))
    old.add_entities([dict(entity_name="A"), dict(entity_name="B")], source_doc="a")
    old.save()
    store = Store(tmp_path)
    Builder(store, Extractor()).build([doc(text="OA依赖MySQL。OA连接到MySQL。")])
    assert store.get_stats()["relations"] == {"DEPENDS_ON": 1, "CONNECTS_TO": 1, "CO_OCCURS": 1}
    store.remove_document("a")
    assert len(Store(tmp_path).graph) == 0
    assert len(KGStore(str(tmp_path)).graph) == 2


def test_checkpoint_restore(tmp_path):
    store = Store(tmp_path)
    Builder(store, Extractor()).build([doc()])
    snapshot = tmp_path / "checkpoint.db"
    store.checkpoint(snapshot)
    store.clear()
    store.restore(snapshot)
    assert len(Store(tmp_path).graph) == 2
    with pytest.raises(FileExistsError):
        store.checkpoint(snapshot)


def topology(path):
    store = Store(path)
    Builder(store, Extractor()).build([doc(), doc("b", "MySQL依赖Redis。"), doc("c", "Redis依赖Oracle。")])
    return store


def test_path_and_semantic_depth(tmp_path):
    store = topology(tmp_path)
    assert store.rank_chunks("OA系统", []) == ["a:1", "b:1"]
    assert "Oracle" in store.to_context_string("OA", depth=3)
    assert store.find_shortest_path("OA", "Oracle")["length"] == 3
    assert store.find_shortest_path("Oracle", "OA").get("error")
    assert store.find_shortest_path("Oracle", "OA", "impact")["length"] == 3
    start = store.search_nodes("MySQL")[0]["id"]
    assert len(store.extract_subgraph(start, mode="impact")["edges"]) == 1
    assert not store.extract_subgraph(start, mode="fault")["edges"]


def test_rrf_and_refusal(tmp_path):
    from utils.retrieval import HybridRetriever, RetrievalConfig

    store = topology(tmp_path)
    corpus = [(k + ":1", txt, {"source": k}) for k, txt in (("a", "OA依赖MySQL。"), ("b", "MySQL依赖Redis。"))]
    r = HybridRetriever(
        config=RetrievalConfig(min_bm25_score=10.25),
        dense_search=lambda q, k: [(*corpus[0], 0.99)],
        corpus_fn=lambda: (1, corpus),
    )
    r.graph_search = store.rank_chunks
    result = r.retrieve("OA")
    assert result.debug["graph_count"] == 2 and len(result.hits) == 2
    r.dense_search = lambda q, k: []
    assert r.retrieve("OA").refused
    r.graph_search = lambda q, d: 1 / 0
    assert r.retrieve("OA").debug["graph_error"] == "ZeroDivisionError"


def test_file_directives_are_not_executed_or_stored_with_secrets(tmp_path):
    store = Store(tmp_path)
    Builder(store, Extractor()).build(
        [doc(text="[mysqld]\nport=3306\npassword=not-public\n[client]\nhost=internal\nnginx -c /cfg/app.conf")]
    )
    assert store.get_stats()["relations"] == {"HAS_PARAMETER": 1, "CONFIGURED_BY": 1}
    assert "3306" not in store.to_context_string("MySQL")
    assert store.related("MySQL")[0]["evidence"][0]["anchor"] == "[mysqld]"
    assert "not-public" not in str(store.overview())


def test_reconcile_removes_deleted_vector_evidence(tmp_path):
    store = Store(tmp_path)
    Builder(store, Extractor()).build([doc(), doc("b")])
    assert store.reconcile([doc().metadata]) == 1
    assert store.get_stats()["chunks"] == 1
    assert store.related("OA")[0]["sources"] == ["a"]


def test_offline_export_restore_never_overwrites(tmp_path):
    from scripts.graph_snapshot import snapshot, NAME
    import json

    store = topology(tmp_path)
    out = tmp_path / "export"
    assert snapshot(store.path, out, True) == 3
    facts = [json.loads(line) for line in (out / "facts.jsonl").read_text(encoding="utf8").splitlines()]
    assert len(facts) == 3 and facts[0]["reference"]["uid"] == "a:1"
    with pytest.raises(FileExistsError):
        snapshot(store.path, out)
    rollback = tmp_path / "rollback"
    snapshot(out / NAME, rollback)
    assert Store(rollback).overview() == store.overview()


def test_migration_cli_on_readonly_copy(tmp_path, monkeypatch):
    import sys
    import importlib
    from knowledge_graph import migration

    docs = [doc("a"), doc("b")]
    fake = SimpleNamespace(
        count=lambda: len(docs),
        get=lambda include: {"documents": [d.page_content for d in docs], "metadatas": [d.metadata for d in docs]},
    )
    client = SimpleNamespace(get_collection=lambda name: fake)
    chroma = SimpleNamespace(PersistentClient=lambda path: client)
    original = importlib.import_module
    monkeypatch.setattr(
        importlib, "import_module", lambda name, *a, **k: chroma if name == "chromadb" else original(name, *a, **k)
    )
    (tmp_path / "chroma_db").mkdir()
    (tmp_path / "chroma_db/chroma.sqlite3").touch()
    out = tmp_path / "new"
    monkeypatch.setattr(sys, "argv", ["migration", "--snapshot", str(tmp_path), "--output", str(out), "--rules-only"])
    migration.main()
    assert Store(out).get_stats()["evidence"] == 2
