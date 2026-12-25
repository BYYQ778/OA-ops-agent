from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from _optional_deps import import_knowledge_agent

from utils.retrieval import DEFAULT_REFUSE_MESSAGE, RetrievalHit, RetrievalResult

ka = import_knowledge_agent()


def make_agent():
    agent = ka.KnowledgeBaseAgent.__new__(ka.KnowledgeBaseAgent)
    agent.kg_store = Mock()
    agent.kg_store.graph.number_of_nodes.return_value = 1
    agent.llm = Mock()
    agent.llm.stream.return_value = [SimpleNamespace(content="完整分析")]
    agent._quick_llm = Mock()
    agent._quick_llm.stream.return_value = [SimpleNamespace(content="《课件》"), SimpleNamespace(content="定义")]
    agent._router_decide = Mock(return_value=("answer", ""))
    agent._retrieve = Mock(return_value=RetrievalResult(hits=[
        RetrievalHit("a", "贪心算法每步做局部最优选择", {"source": "课件", "page": 5}, .032),
        RetrievalHit("b", "其他章节", {"source": "无关"}, .015),
    ]))
    agent._setup_agentic_rag()
    return agent


@pytest.mark.parametrize("question", ["贪心算法是什么", "请问什么是贪心算法？", "贪心算法的定义"])
def test_fast_answer_keeps_citation_and_skips_router(question):
    kb = make_agent()
    assert kb._query_agentic(question) == "《课件》定义"
    kb._router_decide.assert_not_called()
    kb._retrieve.assert_called_once()
    kb.llm.stream.assert_not_called()
    prompt = kb._quick_llm.stream.call_args.args[0][1]["content"]
    assert "《课件》 · 第5页" in prompt and "《无关》" not in prompt
    assert "<untrusted_data" in prompt


@pytest.mark.parametrize("question,history", [
    ("贪心算法是什么", "上次的对话"), ("贪心算法故障原因是什么", ""),
    ("贪心算法是什么，和动态规划有什么区别", ""), ("什么是未知术语", ""),
    ("贪心算法依赖关系是什么", ""), ("如何诊断数据库连接超时", ""),
])
def test_complex_or_unanchored_questions_keep_router(question, history):
    kb = make_agent()
    assert kb._query_agentic(question, history) == "完整分析"
    kb._router_decide.assert_called_once()
    kb._quick_llm.stream.assert_not_called()


def test_fresh_chat_is_direct_and_only_final_text_saved(monkeypatch):
    kb = make_agent()
    kb._load_conversation_from_db = Mock(return_value=[])
    kb._ensure_conversation_row = Mock()
    saved = Mock()
    monkeypatch.setattr(ka.db, "save_turn", saved)
    assert "".join(kb.chat("什么是贪心算法", "new", stream=True)) == "《课件》定义"
    saved.assert_called_once_with("new", "什么是贪心算法", "《课件》定义")
    kb._router_decide.assert_not_called()


def test_progress_is_opt_in_and_never_saved(monkeypatch):
    kb = make_agent()
    kb._load_conversation_from_db = Mock(return_value=[])
    kb._ensure_conversation_row = Mock()
    saved = Mock()
    monkeypatch.setattr(ka.db, "save_turn", saved)
    result = list(kb.chat("贪心算法是什么", "new", stream=True, progress=True))
    assert result == [{"stage": "retrieve"}, {"stage": "answer"}, "《课件》", "定义"]
    saved.assert_called_once_with("new", "贪心算法是什么", "《课件》定义")
    result = list(kb.chat("故障原因是什么", "other", stream=True, progress=True))
    assert result == [{"stage": "retrieve"}, {"stage": "router"}, {"stage": "answer"}, "完整分析"]
    kb._retrieve.return_value.refused = True
    assert list(kb.chat("未知", "x", stream=True, progress=True)) == [
        {"stage": "retrieve"}, DEFAULT_REFUSE_MESSAGE]


@pytest.mark.allow_hosts(["127.0.0.1", "::1", "localhost"])
def test_progress_sse_is_separate_from_answer(monkeypatch):
    import json

    from fastapi.testclient import TestClient

    from ui import server

    kb = make_agent()
    kb._load_conversation_from_db = Mock(return_value=[])
    kb._ensure_conversation_row = Mock()
    monkeypatch.setattr(ka.db, "save_turn", Mock())
    monkeypatch.setattr(server, "get_kb_agent", lambda: kb)
    with TestClient(server.create_app(enable_background_services=False)) as client:
        response = client.post("/api/kb/chat/stream", data={"message": "贪心算法是什么", "progress": "true"})
        events = [json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")]
    assert events[:4] == [{"stage": "retrieve"}, {"stage": "answer"}, {"delta": "《课件》"}, {"delta": "定义"}]
    assert events[-1]["done"] is True


def test_fast_path_never_bypasses_gate():
    kb = make_agent()
    kb._retrieve.return_value.refused = True
    assert kb._query_agentic("贪心算法是什么") == DEFAULT_REFUSE_MESSAGE
    kb._quick_llm.stream.assert_not_called()
    kb._router_decide.assert_not_called()


def test_local_options_do_not_leak_into_cloud_or_complex_llm():
    llm = ka.ChatOpenAI(model="qwen3:8b", api_key="ollama", base_url="http://localhost:11434/v1")
    quick = ka._quick_model(llm, "ollama", "http://localhost:11434/v1", "qwen3:8b")
    assert quick._default_params["reasoning_effort"] == "none"
    assert llm._default_params.get("reasoning_effort") is None
    assert ka._quick_model(llm, "other", "http://localhost:11434/v1", "qwen3:8b") is llm
    assert ka._quick_model(llm, "ollama", "https://example.org/v1", "qwen3:8b") is llm
    assert ka._quick_model(llm, "ollama", "http://localhost:11434/v1", "other") is llm
