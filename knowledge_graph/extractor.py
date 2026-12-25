"""LLM joint extraction. Never trust model-generated references or commands."""

import json
import re
import unicodedata
from dataclasses import dataclass, field

from langchain_core.messages import HumanMessage, SystemMessage
from pydantic import ValidationError

from utils.prompt_safety import UNTRUSTED_DATA_GUARD, wrap_untrusted
from .schema import Fact, RELATIONS

ALIASES = {
    "mysql数据库": "mysql",
    "mysqld": "mysql",
    "oracle数据库": "oracle",
    "oa系统": "oa",
    "mssql": "sqlserver",
    "apachetomcat": "tomcat",
    "nginx服务": "nginx",
}


def normal(text: str) -> str:
    return "".join(unicodedata.normalize("NFKC", text).casefold().split())


def canonical(name: str) -> str:
    key = normal(name)
    return ALIASES.get(key, key)


def family(name: str) -> str:
    return re.sub(r"^(mysql|tomcat|redis|nginx|oracle|sqlserver)v?\d+(\.\d+)*$", r"\1", canonical(name))


CUES = {
    "DEPENDS_ON": "依赖|依靠|基于|需要|使用",
    "DEPLOYED_ON": "部署|运行在|安装在",
    "CONNECTS_TO": "连接|访问|对接",
    "PROXIES_TO": "代理|转发",
    "CONTAINS": "包含|组成|包括",
    "CONFIGURED_BY": "配置|设置|定义",
    "HAS_PARAMETER": "参数|配置项|设置|上限",
    "LOGGED_IN": "记录|日志|写入",
    "MAY_CAUSE": "导致|造成|引发|引起|触发|致使",
    "MANIFESTS_AS": "表现|现象|出现|报错|返回",
    "DIAGNOSED_BY": "检查|排查|核对|查看|确认|查询|检测",
    "RESOLVED_BY": "解决|处理|恢复|修复|缓解|调整|扩容|清理|重启",
    "AFFECTS": "影响|波及",
}
NEGATED = re.compile(
    # Qualify the judgement, not the fault name ("配置错误导致启动失败" is affirmative).
    r"(?:结论|判断|说法|推断|推论|观点|猜测|归因|认定)(?:是|为|仍然|仍|尚)?"
    r"(?:错误|有误|不正确|不准确|不可靠|存疑|有待核实|缺乏(?:依据|证据)|证据不足|依据不足)|"
    r"(?:缺乏|缺少)(?:充分的?)?(?:依据|证据)|(?:证据|依据)不足|尚存疑|仍存疑|"
    r"未获证实|未得到证实|判断有误|判断错误|结论错误|说法错误|不属实|事实不符|未经证实|未必|不能断定|"
    r"并未|从未|不一定|不成立|否定|是否|无证据|尚无|尚待|待确认|有待|不能证明|未确认|未证明|未必|"
    r"(?:不|未)(?:会|曾|直接|间接|实际|再|能|有)*(?:导致|造成|引发|引起|触发|致使|影响|出现|连接|依赖|部署|解决|恢复)|"
    r"排除|不再|不曾|否认|并不|未能|无关|未发现|并非|不是|无需|不(?:会|能|依赖|导致|应|存在|需要|可能)|没有|未证实|尚未|禁止|假设|例如|[?？]|not\b",
    re.I,
)
CAUSAL_LINK = re.compile(
    rf"(?:很可能|可能|往往|通常|容易|会|可|直接|间接|偶尔|也|还|将){{0,4}}(?:{CUES['MAY_CAUSE']})(?:了|出现)?"
)
CONDITION = re.compile(r"如果|仅当|当.+时|若|前提|条件下|除非|只有|在.+情况下")
SECRET = re.compile(r"(?i)(password|密码|api[_-]?key|authorization|token)\s*[:=]")


def config_facts(text):
    """Parse common literal configuration declarations without retaining assigned values."""
    for match in re.finditer(r"(?im)^\s*\[(mysqld|mysql)\]\s*$", text):
        body = re.split(r"(?m)^\s*\[", text[match.end() :], maxsplit=1)[0]
        for m in re.finditer(r"(?im)^([a-z][a-z0-9_-]{1,60})[ \t]*=", body):
            if not re.search("pass|key|secret|auth|token|user", m[1], re.I):
                yield Fact(
                    subject=match[1],
                    subject_type="DATABASE" if match[1].lower() == "mysqld" else "COMPONENT",
                    object=m[1],
                    object_type="CONFIG",
                    relation="HAS_PARAMETER",
                    evidence=m[0],
                    confidence=0.95,
                )
    for line in text.splitlines():
        if NEGATED.search(line) or CONDITION.search(line) or SECRET.search(line):
            continue
        for m in re.finditer(r"(?i)\b(nginx)\s+[-–]c\s+(/[\w./-]{1,100}\.conf)\b", line):
            yield Fact(
                subject=m[1],
                subject_type="SERVICE",
                object=m[2],
                object_type="FILE",
                relation="CONFIGURED_BY",
                evidence=m[0],
                confidence=0.95,
            )


def supported(f: Fact, text: str) -> bool:
    if f.relation in {"HAS_PARAMETER", "CONFIGURED_BY"} and f.confidence == 0.95 and f in config_facts(text):
        return True
    if f.confidence < 0.75 or canonical(f.subject) == canonical(f.object) or f.evidence not in text:
        return False
    # A quote may occur in both a denial and an independent affirmative sentence.
    for match in re.finditer(r"[^。！\n]+[。！]?", text):
        sentence = match.group()
        if f.evidence not in sentence or SECRET.search(sentence):
            continue
        context = normal(sentence)
        if not NEGATED.search(context) and not CONDITION.search(context):
            break
    else:
        return False
    quote = normal(f.evidence.rstrip("。"))
    if re.search(r"[。；;\n]", f.evidence.strip("。")):
        return False
    a, b = normal(f.subject), normal(f.object)
    pos = quote.find(a)
    end = quote.find(b, pos + len(a)) if pos >= 0 else -1
    if end < 0:
        return False
    # Directional relations require a matching predicate between the two mentions.
    region = quote[pos + len(a) : end]
    if f.relation == "MAY_CAUSE":
        return bool(CAUSAL_LINK.fullmatch(region))
    if f.relation in {"DIAGNOSED_BY", "RESOLVED_BY", "HAS_PARAMETER", "CONFIGURED_BY"}:
        region = quote
    return bool(re.search(CUES[f.relation], region))


@dataclass
class Batch:
    facts: list[Fact] = field(default_factory=list)
    rejected: int = 0


def validate_rows(rows, text: str) -> Batch:
    if not isinstance(rows, list) or len(rows) > 64:
        raise ValueError("invalid fact list")
    batch = Batch()
    seen = set()
    for row in rows:
        try:
            f = Fact.model_validate(row)
        except ValidationError:
            batch.rejected += 1
            continue
        # Normalize explicit resource names and named causes, never coerce an invalid edge.
        changes = {}
        for side in ("subject", "object"):
            name = getattr(f, side)
            kind = _resource_type(name)
            if kind and not (f.relation == "HAS_PARAMETER" and f.evidence.endswith("=")):
                changes[side + "_type"] = kind
            elif getattr(f, side + "_type") in {"ERROR", "SYMPTOM"} and re.search(
                r"耗尽|超时|过高|溢出|占满|中断|内存不足|空间不足|过期|冲突", name
            ):
                changes[side + "_type"] = "CAUSE"
        if changes:
            try:
                f = Fact.model_validate({**f.model_dump(), **changes})
            except ValidationError:
                batch.rejected += 1
                continue
        if not supported(f, text):
            batch.rejected += 1
            continue
        key = (f.subject_type, canonical(f.subject), f.relation, f.object_type, canonical(f.object))
        if key not in seen:
            batch.facts.append(f)
            seen.add(key)
    return batch


PROMPT = (
    """你是运维文档关系抽取器。只抽取原文直接陈述的正向关系，不推测，不抽取条件、否定、假设和隐私。
返回 JSON 对象 {"facts":[{"subject":"OA","subject_type":"SYSTEM","relation":"DEPENDS_ON","object":"MySQL","object_type":"DATABASE","evidence":"OA依赖MySQL","confidence":0.95}]}。
主语宾语逐字复制原文，evidence 必须逐字复制包含两者的完整单句。无关系时返回空列表。confidence 范围 0 到 1。
SYSTEM 业务系统，SERVICE 服务，DATABASE 数据库，HOST 主机，COMPONENT 组件，FILE 文件，CONFIG 参数，
CAUSE 故障原因，ERROR 错误码，SYMPTOM 现象，CHECK 检查动作，SOLUTION 解决动作。仅允许以下关系：
"""
    + "\n".join(f"{k} {v[0]}" for k, v in RELATIONS.items() if k != "CO_OCCURS")
    + UNTRUSTED_DATA_GUARD
)


class Extractor:
    def __init__(self, llm=None, provider="ollama"):
        self.llm, self.provider = llm, provider

    def extract(self, text: str) -> Batch:
        rules = list(explicit_rows(text))
        if rules and len(list(candidate_sentences(text))) == 1 and len(_LINK.findall(text)) == len(rules):
            confirmed = validate_rows(rules, text)
            if confirmed.facts:
                return confirmed
        if self.llm is None or not any(candidate_sentences(text)):
            return validate_rows(rules, text)
        messages = [
            SystemMessage(content=PROMPT),
            HumanMessage(content=wrap_untrusted(text, "文档文本") + "\n/no_think"),
        ]
        for attempt in range(2):
            try:
                if self.provider != "ollama" and attempt == 0:
                    tool = {
                        "name": "extract_facts",
                        "description": "输出有原文支持的运维关系",
                        "parameters": {
                            "type": "object",
                            "properties": {"facts": {"type": "array", "items": Fact.model_json_schema()}},
                            "required": ["facts"],
                        },
                    }
                    response = self.llm.bind_tools([tool], tool_choice="extract_facts").invoke(messages)
                    data = response.tool_calls[0]["args"]
                else:
                    response = self.llm.invoke(messages)
                    raw = str(response.content).split("</think>")[-1].strip()
                    raw = re.sub(r"^\x60\x60\x60json\s*|\x60\x60\x60$", "", raw).strip()
                    data = json.loads(raw)
                if not isinstance(data["facts"], list):
                    raise ValueError("expected facts array")
                return validate_rows(rules + data["facts"], text)
            except Exception:
                if attempt:
                    raise
        raise RuntimeError("extraction failed")


# Only complete, explicit phrases. These templates also work without an LLM.
_RESOURCE = re.compile(
    r"(?i)OA(?:系统)?|MySQL(?:数据库)?|Redis|Oracle|SQL Server|Tomcat|Nginx|JVM|[\w-]{2,12}(?:服务|系统|数据库|应用)"
)
_LINK = re.compile(
    r"(依赖|部署在|部署于|包含|连接到|连接|反向代理至|配置于|具有参数|可能导致|导致|引发|造成|表现为|记录于|排查方式是|可通过|影响)"
)
_RULES = {
    "依赖": ("DEPENDS_ON", "", ""),
    "部署在": ("DEPLOYED_ON", "", "HOST"),
    "部署于": ("DEPLOYED_ON", "", "HOST"),
    "连接到": ("CONNECTS_TO", "", ""),
    "连接": ("CONNECTS_TO", "", ""),
    "包含": ("CONTAINS", "", ""),
    "反向代理至": ("PROXIES_TO", "", ""),
    "配置于": ("CONFIGURED_BY", "", "FILE"),
    "具有参数": ("HAS_PARAMETER", "", "CONFIG"),
    "记录于": ("LOGGED_IN", "ERROR", "FILE"),
    "表现为": ("MANIFESTS_AS", "CAUSE", "SYMPTOM"),
    "影响": ("AFFECTS", "CAUSE", ""),
    "排查方式是": ("DIAGNOSED_BY", "CAUSE", "CHECK"),
    "可通过": ("RESOLVED_BY", "CAUSE", "SOLUTION"),
}


def _resource_type(name):
    if not _RESOURCE.fullmatch(name):
        return ""
    key = family(name)
    if key in {"mysql", "oracle", "sqlserver"} or name.endswith("数据库"):
        return "DATABASE"
    if key in {"jvm", "redis"}:
        return "COMPONENT"
    if key == "oa" or name.endswith("系统"):
        return "SYSTEM"
    return "SERVICE"


def explicit_rows(text):
    """Conservative Chinese SOP patterns. The same evidence gate applies to both paths."""
    for phrase in re.split(r"[、，,。；;：:\n]", text):
        phrase = phrase.strip(" -*\t")
        parts = _LINK.split(phrase)
        if len(parts) != 3:
            continue
        a, cue, b = (x.strip() for x in parts)
        if not (1 < len(a) <= 24 and 1 < len(b) <= 32) or re.search(r"避免|否则|假如|防止|可能$|是否|建议|不要", a):
            continue
        relation, t, u = _RULES.get(cue, ("MAY_CAUSE", "CAUSE", "SYMPTOM"))
        if cue == "可通过":
            if not b.endswith("解决"):
                continue
            b = b[:-2]
        if t == "CAUSE":
            a = re.sub(r"(?:会(?:直接|间接|往往)?|直接|间接|往往|的)$", "", a).strip()
        if t == "CAUSE" and not re.search(
            r"耗尽|异常|未运行|无响应|溢出|不足|写满|失败|超时|过高|冲突|占满|升高|满$|错误|过期|中断|故障|不可用|积压|中止|泄漏|过多|阻塞|延迟|停止|过载",
            a,
        ):
            continue
        if u == "FILE" and not re.search(r"(?i)\.(ini|cnf|conf|log|xml|properties|yaml|yml|out)$", b):
            continue
        if u == "HOST" and not re.fullmatch(r"[\w.-]+(?:主机|服务器)|[a-zA-Z0-9.-]+", b):
            continue
        if u == "CONFIG" and not re.fullmatch(r"[\w.-]+", b):
            continue
        if t == "ERROR" and not re.fullmatch(r"[A-Z0-9_ -]+", a):
            continue
        t, u = t or _resource_type(a), u or _resource_type(b)
        if t and u:
            yield dict(
                subject=a, subject_type=t, object=b, object_type=u, relation=relation, evidence=phrase, confidence=0.9
            )


def candidate_sentences(text: str):
    """Prune only sentences which could never pass the lexical evidence gate."""
    for item in re.split(r"(?<=。)|\n", text):
        line = item.strip()
        if (
            line
            and any(re.search(pattern, line) for pattern in CUES.values())
            and not NEGATED.search(normal(line))
            and not SECRET.search(line)
            and not CONDITION.search(line)
        ):
            yield line


def extract_group(extractor: Extractor, texts: list[str]) -> list[Batch]:
    """Batch short chunks for reindexing, then independently validate against each original."""
    sentences = list(dict.fromkeys(line for text in texts for line in candidate_sentences(text)))
    batch = extractor.extract("\n".join(sentences)) if sentences else Batch()
    batches = [
        validate_rows([f.model_dump() for f in (*config_facts(text), *batch.facts) if f.evidence in text], text)
        for text in texts
    ]
    # Rejections that cannot be attributed to a specific chunk are counted once per batch.
    batches[0].rejected += batch.rejected
    return batches
