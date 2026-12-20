"""运维关系白名单。每种关系都有明确方向，旧共现边只读。"""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

RESOURCE = {"SYSTEM", "SERVICE", "DATABASE", "HOST", "COMPONENT"}
FAULT = {"ERROR", "SYMPTOM", "CAUSE"}
KINDS = RESOURCE | FAULT | {"CONFIG", "FILE", "CHECK", "SOLUTION"}
# label, subject types, object types
RELATIONS = {
    "DEPENDS_ON": ("依赖", RESOURCE, RESOURCE),
    "DEPLOYED_ON": ("部署于", RESOURCE - {"HOST"}, {"HOST"}),
    "CONNECTS_TO": ("连接", RESOURCE, RESOURCE),
    "PROXIES_TO": ("代理至", {"SERVICE", "COMPONENT"}, RESOURCE),
    "CONTAINS": ("包含", RESOURCE, RESOURCE | {"FILE"}),
    "CONFIGURED_BY": ("配置于", RESOURCE, {"FILE", "CONFIG"}),
    "HAS_PARAMETER": ("具有参数", RESOURCE | {"FILE"}, {"CONFIG"}),
    "LOGGED_IN": ("记录于", FAULT, {"FILE"}),
    "MAY_CAUSE": ("可能导致", FAULT | {"CONFIG"}, FAULT),
    "MANIFESTS_AS": ("表现为", FAULT, {"ERROR", "SYMPTOM"}),
    "DIAGNOSED_BY": ("排查方式", FAULT, {"CHECK"}),
    "RESOLVED_BY": ("处理方式", FAULT, {"SOLUTION"}),
    "AFFECTS": ("影响", FAULT, RESOURCE),
    "CO_OCCURS": ("历史共现", KINDS, KINDS),
}
CAUSE_TERMS = {
    "disk_full": ("磁盘空间不足", "磁盘满"),
    "mem_high": ("内存使用率过高", "内存不足"),
    "cpu_high": ("CPU负载过高", "CPU使用率过高"),
    "oom": ("内存溢出", "OutOfMemoryError", "OOM"),
    "jvm_heap": ("JVM堆内存过高", "GC频繁"),
    "oa_slow": ("OA响应缓慢", "OA访问缓慢"),
    "http_502": ("HTTP 502", "502 Bad Gateway"),
    "http_503": ("HTTP 503", "503 Service Unavailable"),
    "service_down": ("服务未运行", "服务停止"),
    "port_conflict": ("端口占用", "端口冲突"),
    "mysql_conn": ("MySQL连接异常", "MySQL连接数耗尽", "Too many connections"),
    "mysql_slow": ("MySQL慢查询", "MySQL锁等待"),
    "redis_mem": ("Redis内存不足",),
    "oracle_tablespace": ("Oracle表空间不足",),
    "oracle_undo": ("ORA-01555", "快照过旧"),
    "sqlserver_log": ("SQL Server事务日志已满",),
    "ssl_expired": ("SSL证书过期", "证书过期"),
    "dns_fail": ("DNS解析失败",),
    "net_unreach": ("网络不通", "网络超时"),
    "security_bruteforce": ("暴力破解", "异常登录"),
    "file_handles": ("文件句柄耗尽",),
    "perm_denied": ("权限不足", "Permission denied"),
    "config_error": ("配置解析错误",),
}

Name = Annotated[str, Field(min_length=1, max_length=120)]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True, frozen=True)


class Fact(StrictModel):
    subject: Name
    subject_type: Name
    relation: Name
    object: Name
    object_type: Name
    evidence: str = Field(min_length=3, max_length=650)
    confidence: float = Field(default=0.8, ge=0, le=1)
    scope: Literal["document"] = "document"

    @model_validator(mode="after")
    def check_schema(self):
        if self.relation not in RELATIONS or self.relation == "CO_OCCURS":
            raise ValueError("unsupported semantic relation")
        _, left, right = RELATIONS[self.relation]
        if self.subject_type not in left or self.object_type not in right:
            raise ValueError("invalid endpoint type")
        if self.subject.casefold() == self.object.casefold():
            raise ValueError("self relation")
        return self


class Chunk(StrictModel):
    deployment: str = Field(default="", pattern="^(?:[0-9a-f]{64})?$")
    uid: str = Field(min_length=1)
    source: str = Field(min_length=1)
    file_hash: str = Field(min_length=1)
    text: str = Field(min_length=1)
    section: str = ""
    page: int | None = None

    @property
    def storage_uid(self):
        return f"{self.deployment}:{self.uid}" if self.deployment else self.uid
