import json
from types import SimpleNamespace

import pytest

from knowledge_graph.extractor import Extractor, validate_rows


def candidate(text):
    return dict(subject="磁盘满", subject_type="CAUSE", relation="MAY_CAUSE",
                object="写入失败", object_type="SYMPTOM", evidence=text)


@pytest.mark.parametrize("text", [
    "磁盘满未导致写入失败。", "磁盘满并未导致写入失败。", "磁盘满未 直 接 导 致写入失败。",
    "磁盘满不一定会导致写入失败。", "磁盘满从未引起写入失败。", "磁盘满没有造成写入失败。",
    "磁盘满与缓存异常同时出现写入失败。", "磁盘满，网络中断导致写入失败。",
    "磁盘满导致的并非写入失败。", "磁盘满可能导致写入失败的说法不成立。",
    "磁盘满是否导致写入失败尚无定论。", "磁盘满无证据表明会导致写入失败。",
    "磁盘满导致写入失败已被否定。", "磁盘满导致写入失败尚待确认。",
    "磁盘满导致写入失败的判断有误。", "磁盘满导致写入失败未获证实。",
])
def test_model_candidate_does_not_override_source(text):
    assert not validate_rows([candidate(text)], text).facts
    assert not any(f.subject.startswith("磁盘满") for f in Extractor().extract(text).facts)


def test_reject_clipped_model_quote():
    text = "该说法不成立，磁盘满导致写入失败。"
    assert not validate_rows([candidate("磁盘满导致写入失败")], text).facts
    assert not validate_rows([candidate("磁盘满导致写入失败")], "不能断定磁盘满导致写入失败。").facts
    assert not validate_rows([candidate("磁盘满导致写入失败")], "尚无证据说明磁盘满导致写入失败。").facts


@pytest.mark.parametrize("suffix", ["", "。"])
@pytest.mark.parametrize("prefix", ["不能断定", "如果", "密码=测试，"])
def test_repeated_quote_requires_one_independent_valid_sentence(prefix, suffix):
    quote = "磁盘满导致写入失败"
    row = candidate(quote + suffix)
    valid = quote + "。"
    invalid = prefix + valid
    for source in (invalid + valid, valid + invalid, invalid * 1200 + valid):
        assert len(validate_rows([row], source).facts) == 1
    assert not validate_rows([row], invalid * 1200).facts
    assert not validate_rows([row], invalid + "不能断定" + valid).facts


def test_repeated_noncausal_evidence_does_not_cross_sentence_boundaries():
    quote = "审批系统依赖网关服务"
    row = dict(subject="审批系统", subject_type="SYSTEM", relation="DEPENDS_ON",
               object="网关服务", object_type="SERVICE", evidence=quote)
    assert validate_rows([row], "不能断定" + quote + "\n" + quote).facts
    assert not validate_rows([row], "不能断定" + quote + "。审批系统依赖。网关服务").facts
    assert not validate_rows([row], "不能断定" + quote + "。" + quote + "尚待确认。").facts


@pytest.mark.parametrize("link", ["导致", "可能导致", "会直接引起", "引发", "往往会造成"])
def test_positive_cause_is_still_accepted(link):
    text = f"磁盘满{link}写入失败。"
    assert validate_rows([candidate(text)], text).facts
    assert Extractor().extract("服务未运行导致访问失败。").facts
    assert Extractor().extract("磁盘空间不足导致文件无法写入。").facts


def test_reopen_quarantines_denied_legacy_candidate(tmp_path):
    from knowledge_graph.builder import Builder
    from knowledge_graph.store import Store

    store = Store(tmp_path)
    Builder(store, Extractor()).build([SimpleNamespace(
        metadata=dict(source="a", file_hash="a", chunk_index=1), page_content="磁盘满导致写入失败。"
    )])
    with store.connect() as db:
        db.execute("UPDATE chunks SET facts=?", (json.dumps([candidate("磁盘满未导致写入失败。")]),))
    assert not Store(tmp_path).related("磁盘满")


@pytest.mark.parametrize("suffix", [
    "，该结论不正确", "，这个判断是错误的", "，这一说法缺乏依据", "的结论不正确",
    "的说法是错误的", "这一结论尚存疑", "，该推断并不可靠", "；该说法有误", "，这一结论证据不足",
])
def test_retracted_cause_is_neither_extracted_nor_published(tmp_path, suffix):
    from knowledge_graph.builder import Builder
    from knowledge_graph.store import Store

    quote = "磁盘满导致写入失败"
    text = quote + suffix + "。"
    assert not validate_rows([candidate(quote)], text).facts
    assert not validate_rows([candidate(text)], text).facts
    assert not Extractor().extract(text).facts
    store = Store(tmp_path)
    Builder(store, Extractor()).build([SimpleNamespace(
        metadata=dict(source="a", file_hash="a", chunk_index=1), page_content=text + "服务未运行导致访问失败。"
    )])
    for graph in (store, Store(tmp_path)):
        assert not graph.search_nodes("磁盘满")
        assert graph.search_nodes("服务未运行")


def test_fault_names_are_not_retractions():
    assert Extractor().extract("配置错误导致启动失败。").facts
    assert Extractor().extract("磁盘满导致写入失败，日志显示错误代码。").facts


def test_old_clipped_cause_needs_original_context(tmp_path, monkeypatch):
    import hashlib

    from _optional_deps import import_knowledge_agent

    from knowledge_graph.builder import Builder, as_chunk
    from knowledge_graph.store import Store

    store = Store(tmp_path)
    docs = [SimpleNamespace(metadata=dict(source=name, file_hash=name, chunk_index=1), page_content=text)
            for name, text in [("a", "磁盘满导致写入失败，该结论不正确。"), ("b", "磁盘满导致写入失败。")]]
    builder = Builder(store, Extractor())
    builder.build(docs)
    with store.connect() as db:
        for doc in docs:
            raw = as_chunk(doc).model_dump_json(exclude={"deployment"})
            db.execute("UPDATE chunks SET digest=?, facts=? WHERE source=?", (
                hashlib.sha256(raw.encode()).hexdigest(), json.dumps([candidate("磁盘满导致写入失败")]),
                doc.metadata["source"],
            ))
    reopened = Store(tmp_path)
    assert not reopened.search_nodes("磁盘满")
    reopened.verify_legacy_causes([as_chunk(doc) for doc in docs])
    assert reopened.related("磁盘满")[0]["sources"] == ["b"]

    ka = import_knowledge_agent()
    monkeypatch.setattr(ka, "data_override", lambda: tmp_path)
    tmp_path.joinpath("knowledge_graph").mkdir()
    store.checkpoint(tmp_path / "knowledge_graph" / "ops-v2.sqlite3")
    agent = ka.KnowledgeBaseAgent.__new__(ka.KnowledgeBaseAgent)
    agent.llm = None
    agent.retriever = SimpleNamespace()
    agent.vector_store = SimpleNamespace(get=lambda include: {
        "metadatas": [doc.metadata for doc in docs] + [{"source": "x", "file_hash": "x", "chunk_index": 0}],
        "documents": [doc.page_content for doc in docs] + ["   "] if "documents" in include else None,
    })
    agent._init_kg()
    assert agent.kg_store.related("磁盘满")[0]["sources"] == ["b"]
    assert Builder(reopened, Extractor()).build(docs) == 2
    assert Store(tmp_path).related("磁盘满")[0]["sources"] == ["b"]
