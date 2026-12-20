"""Small held-out extraction smoke set, independent of the model prompt."""

import json
import argparse
from langchain_openai import ChatOpenAI
from knowledge_graph.extractor import Extractor, canonical

SAMPLES = [
    ("审批系统依赖Oracle。", "审批系统", "SYSTEM", "DEPENDS_ON", "Oracle", "DATABASE"),
    ("Tomcat部署在应用服务器。", "Tomcat", "SERVICE", "DEPLOYED_ON", "应用服务器", "HOST"),
    ("门户服务连接MySQL。", "门户服务", "SERVICE", "CONNECTS_TO", "MySQL", "DATABASE"),
    ("Nginx反向代理至Tomcat。", "Nginx", "SERVICE", "PROXIES_TO", "Tomcat", "SERVICE"),
    ("办公系统包含审批服务。", "办公系统", "SYSTEM", "CONTAINS", "审批服务", "SERVICE"),
    ("MySQL配置于my.ini。", "MySQL", "DATABASE", "CONFIGURED_BY", "my.ini", "FILE"),
    ("Redis具有参数maxmemory。", "Redis", "COMPONENT", "HAS_PARAMETER", "maxmemory", "CONFIG"),
    ("ORA-01555记录于alert.log。", "ORA-01555", "ERROR", "LOGGED_IN", "alert.log", "FILE"),
    ("磁盘满可能导致写入失败。", "磁盘满", "CAUSE", "MAY_CAUSE", "写入失败", "SYMPTOM"),
    ("网络超时表现为页面卡顿。", "网络超时", "CAUSE", "MANIFESTS_AS", "页面卡顿", "SYMPTOM"),
    ("内存溢出的排查方式是检查堆内存。", "内存溢出", "CAUSE", "DIAGNOSED_BY", "检查堆内存", "CHECK"),
    ("磁盘空间不足可通过扩容解决。", "磁盘空间不足", "CAUSE", "RESOLVED_BY", "扩容", "SOLUTION"),
    ("DNS解析失败影响门户服务。", "DNS解析失败", "CAUSE", "AFFECTS", "门户服务", "SERVICE"),
    ("已排除端口冲突导致服务启动失败。",),
    ("服务器上有Redis和Oracle。",),
    ("如果门户依赖缓存，则需要额外配置。",),
]


HOLDOUT = [
    ("报表服务依赖Redis。", "报表服务", "SERVICE", "DEPENDS_ON", "Redis", "COMPONENT"),
    ("网关服务连接到Oracle。", "网关服务", "SERVICE", "CONNECTS_TO", "Oracle", "DATABASE"),
    ("归档区写满导致单据无法保存。", "归档区写满", "CAUSE", "MAY_CAUSE", "单据无法保存", "SYMPTOM"),
    ("线程池耗尽表现为接口卡顿。", "线程池耗尽", "CAUSE", "MANIFESTS_AS", "接口卡顿", "SYMPTOM"),
    ("证书过期影响邮件服务。", "证书过期", "CAUSE", "AFFECTS", "邮件服务", "SERVICE"),
    ("Oracle配置于listener.ora。", "Oracle", "DATABASE", "CONFIGURED_BY", "listener.ora", "FILE"),
    ("应用服务运行在主机web-01。", "应用服务", "SERVICE", "DEPLOYED_ON", "主机web-01", "HOST"),
    ("回调服务不再依赖MySQL。",),
    ("未发现磁盘不足导致页面异常。",),
    ("Oracle 和 Tomcat 均为测试环境组件。",),
]


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rules-only", action="store_true")
    parser.add_argument("--holdout", action="store_true")
    args = parser.parse_args()
    llm = (
        None
        if args.rules_only
        else ChatOpenAI(
            model="qwen3:8b",
            base_url="http://127.0.0.1:11549/v1",
            api_key="local",
            temperature=0,
            timeout=120,
            max_retries=0,
        )
    )
    extractor = Extractor(llm)
    expected, actual = set(), set()
    for i, (text, *gold) in enumerate(HOLDOUT if args.holdout else SAMPLES):
        if gold:
            a, t, r, b, u = gold
            expected.add((i, canonical(a), t, r, canonical(b), u))
        batch = extractor.extract(text)
        for f in batch.facts:
            actual.add((i, canonical(f.subject), f.subject_type, f.relation, canonical(f.object), f.object_type))
        print(i, batch.rejected, [f.relation for f in batch.facts], flush=True)

    def entities(rows):
        return {(i, a, t) for i, a, t, _, _, _ in rows} | {(i, b, u) for i, _, _, _, b, u in rows}

    for name, a, b in [("entities", entities(actual), entities(expected)), ("relations", actual, expected)]:
        print(
            name,
            json.dumps(
                dict(
                    predicted=len(a),
                    expected=len(b),
                    correct=len(a & b),
                    precision=len(a & b) / max(1, len(a)),
                    recall=len(a & b) / len(b),
                    errors=sorted(a - b),
                ),
                ensure_ascii=False,
            ),
        )


if __name__ == "__main__":
    main()
