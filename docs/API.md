# 接口调用示例

[接口手册](../API.md)维护路径、角色和字段限制。以下使用虚构输入，在已有授权的实例中调用。旧版的完整返回结构和实测数据见[历史样例](archive/API-2026-09.md)。

## 从日志生成诊断报告

向 `POST /api/v1/incidents/analyze` 发送 JSON。该操作会保存报告，不会执行修复。

```json
{"service":"oa-demo","log_text":"ERROR No space left on device","include_llm":false}
```

先检查 `saved`，再查看 `report.status` 和 `report.incident_id`。如果状态为 `uncertain`，读出 `uncertain_reasons` 和候选原因，补充同一故障时段的证据。

## 只检索知识库

向 `POST /api/v1/rag/query` 发送 JSON。

```json
{"question":"磁盘写满时先检查哪些目录？","top_k":3}
```

`available=false` 表示检索服务暂不可用。服务可用时还要检查 `refused`，证据不足时不要从空结果推断结论。

## 接收流式回答

向 `POST /api/kb/chat/stream` 提交表单字段 `message`、`conversation_id` 和可选的 `progress=true`。下方为事件格式示意，实际阶段和文本会变化。

```text
data: {"stage":"router"}

data: {"delta":"请检查磁盘使用率。"}

data: {"done":true,"conversation_id":"demo"}
```

只把 `delta` 拼入正文。收到 `error` 或连接提前结束时保留失败状态。进度事件可能省略。
