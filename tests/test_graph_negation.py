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


@pytest.mark.parametrize("link", ["导致", "可能导致", "会直接引起", "引发", "往往会造成"])
def test_positive_cause_is_still_accepted(link):
    text = f"磁盘满{link}写入失败。"
    assert validate_rows([candidate(text)], text).facts
    assert Extractor().extract("服务未运行导致访问失败。").facts
    assert Extractor().extract("磁盘空间不足导致文件无法写入。").facts


def test_reopen_quarantines_denied_legacy_candidate(tmp_path):
    from knowledge_graph.store import Store
    from knowledge_graph.builder import Builder

    store = Store(tmp_path)
    Builder(store, Extractor()).build([SimpleNamespace(
        metadata=dict(source="a", file_hash="a", chunk_index=1), page_content="磁盘满导致写入失败。"
    )])
    with store.connect() as db:
        db.execute("UPDATE chunks SET facts=?", (json.dumps([candidate("磁盘满未导致写入失败。")]),))
    assert not Store(tmp_path).related("磁盘满")
