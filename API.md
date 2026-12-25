# 接口手册

适用于 2026-12-25 本地源码（声明版本 3.0.1）。默认本机地址为 `http://127.0.0.1:7860`。当前应用的 OpenAPI 声明了 66 个 API 操作和两个页面。下表由 `create_app(False).openapi()` 的方法与路径交叉核对中间件生成。交互式参数表见运行实例的 `/docs`，JSON 定义在 `/openapi.json`。示例与流式格式另见 [扩展文档](docs/API.md)。

## 连接与错误处理

- 登录用 `POST /api/auth/login`，JSON 字段为 `username` 和 `password`。客户端保留 `oa_session` Cookie，通过 `GET /api/auth/session` 确认模式与角色。只有受信任的单人本机环境适合启用回环直通。
- `/api/v1` 下的 POST 接收 JSON。其余业务 POST 主要使用表单。上传用 multipart 的 `file` 字段，文档上限 20 MiB，OCR 上限 8 MiB，整个请求体上限 21 MiB。浏览器写请求需满足同源检查。代理配置见 [部署说明](DEPLOYMENT.md)。
- 使用响应头 `X-Request-ID` 关联日志。401 需要登录，403 表示权限、目标或来源被拒绝，404 包含无权查看的报告，409 表示操作冲突或确认失效，413 表示请求体过大，422 表示参数不合规，429 表示限流，502/503/504 分别可能表示工具失败、服务不可用或超时。超时后先核实任务状态。部分旧接口会在 HTTP 200 中返回 `ok=false`、`error` 或文字诊断结果，客户端仍需检查业务结果。
- `GET /api/health` 判断进程存活。`GET /api/ready` 检查 SQLite 可访问性，失败返回 503。独立查看 `kb_state` 的 loading、ready、unavailable，避免误把 HTTP 存活当作知识库可答。
- 普通诊断使用固定工具，viewer 访问网络、数据库和证书目标还需管理员预设 `security.viewer_targets`。HTTP 跨主机重定向必须重新发起独立诊断。

## 核心调用

| 入口 | 输入及约束 | 成功与失败的判据 |
|---|---|---|
| `POST /api/inspect/run` | 按部署配置执行，需 admin | 检查结果文本、模式及采集错误。已有任务运行时返回 409。未保存或采集失败时返回 503，仪表盘不会发布该次成功事件 |
| `POST /api/inspect/start`、`adjust` | 表单 `interval`，5 到 86400 秒 | 用 `GET /api/inspect/status` 确认调度状态 |
| `GET /api/inspect/history` | `days` 为 1 到 365，默认 7 | 数据库持久化历史 |
| `GET /api/dashboard/history` | `minutes` 为 1 到 1440，默认 60 | 当前进程内存窗口，最多 720 个采样点 |
| `POST /api/log/analyze` | 表单 `log_text` 最多 250000 个字符 | 规则解析。缺少证据时保留不确定性 |
| `POST /api/v1/incidents/analyze` | `log_text`、`service`、`host`、`alerts`、`inspection_results`、`use_latest_inspection`、`include_llm` | 输入数组各不超过 128 项。启用最近巡检且未传可用结果时读取最近有效批次（24 小时内，最多 64 条）。巡检中或最近一次未保存时返回 409。仅依赖巡检且无可用真实批次时也返回 409。按报告 ID 和调用身份读取 |
| `POST /api/v1/rag/query` | `question` 最多 8000 个字符，`top_k` 默认 5，处理时限制在 1 至 20 | 检查可用性、拒答标志与引用 |
| `POST /api/kb/ask` | 表单 `question`，最多 8000 个字符 | 单次问答 |
| `POST /api/kb/chat`、`chat/stream` | 表单 `message` 为 1 到 8000 个字符，`conversation_id` 默认 default | 同一身份和会话存在进行中请求时拒绝重入，完整轮次才写历史 |
| `POST /api/kb/batch-ask` | 表单 `questions` 按换行拆分，最多 80000 字符，每题最多 8000 字符 | 超过配置数量会截断，上限 20 题。每批最多 5 路，最多 2 批同时执行，重复问题复用同一个结果 |
| `POST /api/config/save` | 表单 `provider`、`model`、`base_url`、`api_key` | 只读部署返回 403。云端地址必须为 HTTPS，改地址需提供对应密钥。保存后观察知识库状态 |

### 事件流

`GET /api/dashboard/stream` 可用 EventSource 订阅，断线后以最新快照恢复。`POST /api/kb/chat/stream` 用 fetch 读取 `text/event-stream`，按空行分帧，解析 `data:` 后的 JSON。流式请求可另传布尔表单字段 `progress`，默认 `false`。设为 `true` 时可收到 `stage` 事件（`retrieve`、`router`、`graph`、`answer`）。阶段可能重复或省略，不能将其拼入回答正文或对话历史。正文增量字段为 `delta`，收到 `done=true` 和 `conversation_id` 才算正常完成。`error` 或提前断开视为失败，避免自动重放。停止接收不会强制杀死底层模型请求。

### 知识库删除与清空

1. admin 向 `POST /api/operations/preview` 提交表单 `path`，只允许 `/api/kb/delete` 或 `/api/kb/clear`。删除时 `target` 填具体文档名，清空时留空。预览不会修改知识库。
2. 展示返回的 `level`、`effect` 和 `target`，等待用户明确确认。不要把 `approval` 写入日志、链接或长期存储。
3. 同一会话在 120 秒内向上述目标路径 POST，使用 `X-OA-Approval` 请求头携带令牌。删除时表单 `doc_name` 必须与预览完全相同。重放、目标不符、过期或服务重启后均需重新预览。此协议没有独立第二审批人。

## 路由与最低角色

公开仅表示认证门放行，登录仍需有效凭据。admin 包含 viewer 的权限。静态资源、框架自动生成的文档路由没有列入下表。

|方法|路径|最低角色|
|---|---|---|
|GET|`/api/health`|公开|
|GET|`/api/ready`|viewer|
|GET|`/api/dev/version`|公开|
|POST|`/api/auth/login`|公开|
|POST|`/api/auth/logout`|公开|
|GET|`/api/auth/session`|公开|
|POST|`/api/v1/incidents/analyze`|viewer|
|GET|`/api/v1/incidents`|viewer|
|GET|`/api/v1/incidents/{incident_id}`|viewer|
|POST|`/api/v1/rag/query`|viewer|
|GET|`/api/v1/evals/latest`|viewer|
|GET|`/api/v1/metrics`|viewer|
|POST|`/api/operations/preview`|admin|
|GET|`/`|viewer|
|GET|`/login`|公开|
|POST|`/api/inspect/run`|admin|
|POST|`/api/inspect/start`|admin|
|POST|`/api/inspect/stop`|admin|
|POST|`/api/inspect/adjust`|admin|
|GET|`/api/inspect/status`|viewer|
|GET|`/api/inspect/history`|viewer|
|GET|`/api/db/overview`|viewer|
|POST|`/api/log/analyze`|viewer|
|POST|`/api/log/ocr`|viewer|
|POST|`/api/ssl/check`|viewer|
|POST|`/api/ssl/batch`|viewer|
|POST|`/api/net/ping`|viewer|
|POST|`/api/net/port`|viewer|
|POST|`/api/net/dns`|viewer|
|POST|`/api/net/trace`|viewer|
|POST|`/api/net/http`|viewer|
|POST|`/api/db/mysql`|viewer|
|POST|`/api/db/mysql/slow`|viewer|
|POST|`/api/db/redis`|viewer|
|POST|`/api/db/mssql`|viewer|
|POST|`/api/db/oracle`|viewer|
|POST|`/api/sec/ssh`|viewer|
|POST|`/api/sec/login`|viewer|
|POST|`/api/sec/firewall`|viewer|
|POST|`/api/sec/ports`|viewer|
|POST|`/api/sec/cron`|viewer|
|POST|`/api/sec/all`|viewer|
|GET|`/api/dashboard/metrics`|viewer|
|GET|`/api/dashboard/stream`|viewer|
|GET|`/api/dashboard/history`|viewer|
|GET|`/api/config/model`|viewer|
|POST|`/api/config/save`|admin|
|POST|`/api/kb/ask`|viewer|
|POST|`/api/kb/import`|admin，知识库未就绪返回 503（state、detail、result），文档导入失败返回 422|
|GET|`/api/kb/list`|viewer|
|GET|`/api/kb/stats`|viewer|
|GET|`/api/kb/document/{doc_name}`|viewer|
|POST|`/api/kb/delete`|admin|
|POST|`/api/kb/clear`|admin|
|POST|`/api/kb/chat`|viewer|
|POST|`/api/kb/chat/stream`|viewer|
|POST|`/api/kb/chat/clear`|admin|
|GET|`/api/kb/chat/history`|viewer|
|GET|`/api/kb/conversations`|viewer|
|POST|`/api/kb/conversation`|viewer|
|POST|`/api/kb/conversation/delete`|admin|
|POST|`/api/kb/conversation/rename`|admin|
|POST|`/api/kb/batch-ask`|viewer|
|POST|`/api/kg/search`|viewer|
|POST|`/api/kg/explore`|viewer|
|POST|`/api/kg/path`|viewer|
|GET|`/api/kg/stats`|viewer|
|GET|`/api/commands`|viewer|

### 运维语义图谱

查询使用当前进程选定的部署。客户端不能通过请求临时切换客户或项目。部署配置与旧库迁移见[运维语义图谱](docs/运维语义图谱.md)。

沿用四个 viewer 接口和表单请求。搜索支持空关键词和实体类型，最多 30 条。
`/api/kg/explore` 接收 node_id、depth、mode、relation、minimum、offset。语义库深度最多 3 跳，单次最多 100 个节点和 200 条边。node_id 为 * 时按 offset 每页读取 60 条关系。
mode 可选 all、semantic、topology、fault、impact。minimum 为 0 至 1 的最低抽取分，relation 为关系英文名。边中的 evidence 返回最多 5 条引文及文件、章节、页码、分块标识。anchor 为可选的配置段标题。
`/api/kg/path` 支持同名 mode，路径不采纳历史共现。impact 反向穿过依赖边，返回的边仍保留原文方向。统计响应含 labels 和 relations。
诊断报告的 meta.graph_hints 仅提供文档参考，不影响评分。
服务端在启动时固定部署范围。未配置部署时不跨文档连接同名实体。路径端点遇到重名会返回空路径和错误提示，可从搜索结果核对 sources，再将 id 作为 source 或 target 传入。切换范围或从旧版升级后请重新搜索获取有效 ID。
