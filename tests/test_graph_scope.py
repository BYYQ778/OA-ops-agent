from types import SimpleNamespace

import pytest

from knowledge_graph.builder import Builder
from knowledge_graph.extractor import Extractor
from knowledge_graph.store import Store


def doc(name, text, **metadata):
    return SimpleNamespace(page_content=text, metadata=dict(
        source=name, file_hash=name, chunk_uid=name + ":1", chunk_index=1, **metadata
    ))


SITE = {"customer": "甲", "project": "门户", "environment": "生产"}


@pytest.mark.parametrize("other", [{}, {"customer": "乙"}, {"project": "报销"}, {"environment": "测试"}])
def test_no_cross_site_paths(tmp_path, other):
    left, right = (SITE, SITE | other) if other else ({}, {})
    store = Store(tmp_path)
    Builder(store, Extractor()).build([
        doc("a", "审批系统依赖网关服务。", **left), doc("b", "网关服务依赖Redis。", **right)
    ])
    store = Store(tmp_path)
    assert len(store.search_nodes("网关服务")) == 2
    assert store.find_shortest_path("审批系统", "Redis")["length"] == -1
    assert store.find_shortest_path("Redis", "审批系统", "impact")["length"] == -1
    assert "Redis" not in store.to_context_string("审批系统", depth=3)
    assert not store.related("网关服务")
    assert not store.related("审批系统与Redis")
    assert store.rank_chunks("审批系统", ["b:1"]) == ["a:1"]


def test_explicit_same_site_preserves_paths(tmp_path):
    store = Store(tmp_path)
    Builder(store, Extractor()).build([
        doc("a", "审批系统依赖网关服务。", **SITE), doc("b", "网关服务依赖Redis。", **SITE)
    ])
    assert Store(tmp_path).find_shortest_path("审批系统", "Redis")["length"] == 2


def test_server_scope_binding_and_restore(tmp_path):
    from utils.config import deployment_id

    first = Store(tmp_path / "first", deployment=deployment_id(SITE))
    other = Store(tmp_path / "other", deployment=deployment_id(SITE | {"environment": "测试"}))
    builder = Builder(first, Extractor())
    builder.build([doc("a", "审批系统依赖网关服务。"), doc("b", "网关服务依赖Redis。")])
    assert first.find_shortest_path("审批系统", "Redis")["length"] == 2
    with pytest.raises(ValueError):
        builder.build([doc("c", "OA依赖Oracle。", **(SITE | {"customer": "乙"}))])
    with pytest.raises(ValueError):
        other.restore(first.path)
    assert not other.graph


def test_equal_ids_different_sites(tmp_path):
    store = Store(tmp_path)
    a = doc("a", "审批系统依赖网关服务。", **SITE)
    b = doc("a", "审批系统依赖网关服务。", **(SITE | {"customer": "乙"}))
    assert Builder(store, Extractor()).build([a, b]) == 2
    assert len(Store(tmp_path).search_nodes("审批系统")) == 2
    assert not store.rank_chunks("审批系统", ["a:1"])
    with pytest.raises(ValueError):
        store.remove_document("a")
    store.reconcile([a.metadata])
    assert store.get_stats()["chunks"] == 1
    assert Builder(store, Extractor()).build([a]) == 0


def test_scoped_data_dir_rejects_incomplete_config(tmp_path):
    from utils.config import deployment_id, scoped_data_dir

    assert not deployment_id({})
    assert scoped_data_dir(str(tmp_path), "") == str(tmp_path)
    with pytest.raises(ValueError):
        deployment_id({"customer": "甲"})
    paths = {scoped_data_dir(str(tmp_path), deployment_id(SITE | {key: "../other"})) for key in SITE}
    assert len(paths) == 3
    assert all(p.startswith(str(tmp_path)) and ".." not in p for p in paths)
