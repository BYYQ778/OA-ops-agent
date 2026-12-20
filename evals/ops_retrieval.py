"""Run a paired comparison using identical chunks, embeddings, questions and thresholds."""

import argparse
import json
from pathlib import Path
from types import SimpleNamespace
from tempfile import mkdtemp

from evals.runner import load_eval_items, run_pipeline, aggregate
from evals.pipelines import HybridPipeline
from knowledge_graph.builder import Builder
from knowledge_graph.extractor import Extractor
from knowledge_graph.store import Store


def dependencies(work):
    corpus = work / "chains"
    corpus.mkdir()
    questions = []
    for i, (name, service, backend) in enumerate(
        [
            ("审批流程管理系统", "签批服务", "Oracle"),
            ("门户统一登录系统", "身份服务", "Redis"),
            ("会议预约管理系统", "日历服务", "MySQL"),
            ("财务报销管理系统", "凭证服务", "SQL Server"),
            ("电子公文交换系统", "发文服务", "Tomcat"),
            ("在线文档预览系统", "转换服务", "JVM"),
        ]
    ):
        (corpus / f"app{i}.md").write_text(f"{name}依赖{service}。", encoding="utf8")
        (corpus / f"svc{i}.md").write_text(f"{service}依赖{backend}。", encoding="utf8")
        questions.append((f"{name}间接依赖什么组件？", {f"app{i}.md", f"svc{i}.md"}))
    p = HybridPipeline(work / "chain-index")
    p.build_index(corpus)
    graph = Store(work / "chain-graph")
    Builder(graph, Extractor()).build(
        [SimpleNamespace(page_content=t, metadata=dict(m, customer="demo", project="oa", environment="test"))
         for _, t, m in p._corpus_snapshot()[1]]
    )

    def score():
        results = [p.retrieve(q, k=5) for q, _ in questions]
        return dict(
            both=sum(gold.issubset({name for name, _ in hits}) for (_, gold), (hits, _) in zip(questions, results)),
            refused=sum(refused for _, refused in results),
            questions=len(questions),
        )

    baseline = score()
    p.retriever.graph_search = graph.rank_chunks
    return dict(base=baseline, enhanced=score())


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--index-dir", required=True, type=Path)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args()
    base = Path(__file__).resolve().parent
    corpus = base / "corpus"
    items = load_eval_items(base / "dataset/qa_v1.jsonl", corpus, "all")
    args.index_dir.mkdir(exist_ok=True, parents=True)
    work = Path(mkdtemp(dir=args.index_dir))
    pipeline = HybridPipeline(work)
    pipeline.build_index(corpus)
    store = Store(work / "graph")
    docs = [SimpleNamespace(page_content=text, metadata=meta) for _, text, meta in pipeline._corpus_snapshot()[1]]
    Builder(store, Extractor()).build(docs)
    report = {"graph": store.get_stats(), "questions": len(items)}

    def run():
        results = run_pipeline(pipeline, items)
        return aggregate(results["outcomes"], 5)

    report["base"] = run()
    matched = set()

    def graph_query(query, dense):
        hits = store.rank_chunks(query, dense)
        if hits:
            matched.add(query)
        return hits

    pipeline.retriever.graph_search = graph_query
    report["enhanced"] = run()
    report["matched"] = len(matched)
    report["synthetic_chains"] = dependencies(work)
    args.out.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf8")
    print(report["graph"], len(matched))


if __name__ == "__main__":
    main()
