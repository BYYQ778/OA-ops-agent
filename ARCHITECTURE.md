# 架构说明（ARCHITECTURE.md）

> 面向开发者的架构总览：运行形态、处理链、关键机制与扩展点。
> 配套阅读：README（快速开始）· [接口手册](API.md) · [安全规范](SECURITY.md)· [docs/reports/](docs/reports/)（评测）

## 1. 运行形态（同一套代码，三种交付）

| 形态 | 入口 | 说明 |
|---|---|---|
| 源码 Web | `python main.py` | FastAPI + 浏览器访问 `:7860` |
| 桌面版 | `desktop_app.py` | Tk 管理本地服务，工作台使用默认浏览器或 OA 专用 Edge。可选 PyWebView 兼容模式 |
| 绿色版 | `OA运维Agent.exe` | PyInstaller 冻结入口及依赖，优先读取外置 `app/` 业务代码。更新后重新构建并核对一致性 |

桌面主进程处理窗口、单实例锁和启动状态，后端子进程加载模型并提供回环 HTTP 服务。这样可以将界面与模型原生库分开加载。源码启动可用 `--project-backend` 让系统 Python 管理窗口、项目 `env_new` 执行后端。绿色版用同一 EXE 加 `--backend` 派生后端。

```mermaid
flowchart LR
    subgraph GUI["桌面壳主进程 desktop_app.py"]
        W["Tk 本地服务管理窗口"]
    end
    subgraph BE["后端子进程 python --backend"]
        U["Uvicorn + FastAPI :7860"]
        K["KB 预热线程"]
    end
    W -->|"轮询 /api/health"| U
    W -->|"提交工作台网址"| B["默认浏览器或 OA 专用 Edge"]
    B -->|"HTTP 请求"| U
    U -->|"SSE 推送"| B
    U --- K
```

Windows 按当前登录会话和端口限制管理窗口数量。已存在的健康服务可复用。关闭管理窗口时，只有本次启动的后端会收到父管道关闭信号。管理窗口等待后端退出并核对端口释放。关闭网页不会触发此流程。

启动器会等待 `kb_state` 离开 `loading`，允许 `ready` 和 `unavailable` 进入工作台。浏览器启动请求、页面渲染、实时连接和知识库可用性分别核验。详见[桌面验收步骤](DEPLOYMENT.md#windows-desktop)。

## 2. 分层总览

```mermaid
flowchart TB
    F["前端 ui/templates/index.html<br/>workspace.js + dashboard.js + SSE"]
    A["API 层 ui/server.py + ui/routers/<br/>system · auth · incidents · operations 与兼容接口"]
    G["Agent 层 agents/<br/>巡检 · 日志规则 · 知识库问答(RAG2.0) · 根因诊断 · SSL/网络/DB/安全基线 · AI 报告"]
    X["基础设施 utils/<br/>config · database · retrieval · bm25 · chunking · metrics · tracing · scheduler"]
    S["存储 data/<br/>SQLite · Chroma · 语义图谱 SQLite · uploads/"]
    M["模型层<br/>Ollama/DeepSeek(LLM) · sentence-transformers(嵌入) · CnOCR(OCR)"]
    F --> Gate["请求 ID、指标、来源、身份与角色"]
    Gate --> A
    A --> Policy["目标范围、审批、任务互斥与只读工具注册"]
    Policy --> G
    A -->|普通读取| X
    G --> X
    X --> S
    G --> M
    X --> M
```

### Agent 执行流程

```mermaid
flowchart TD
    U["用户请求"] --> R{"入口与任务类型"}
    R -->|固定巡检或诊断| V["身份、目标、参数与并发检查"]
    V --> T["执行固定采集器或注册的诊断工具"]
    T --> O{"收到可用证据？"}
    O -->|否| F["错误、未确认或建议复查"]
    O -->|是| S["结构化结果与证据，必要时生成说明"]
    R -->|知识问答| H["读取本会话近期历史并检索"]
    H --> C{"达到证据门槛？"}
    C -->|否| F
    C -->|是| J{"首轮定义题且命中高排名原文？"}
    J -->|是| A
    J -->|否| D{"需要图谱且图谱可用？"}
    D -->|否| A["依据资料回答，附引用"]
    D -->|是| P["规划受限动作并观察新证据"]
    P --> B{"重复动作或达到步数限制？"}
    B -->|否且需继续| P
    B -->|结束| A
    R -->|知识库删除或清空| Q["管理员预览与单次确认"]
    Q --> W["校验账号、会话、目标与时效后执行"]
    A --> M["完整问答成对写入 SQLite"]
```

`knowledge_base.agentic_rag.fast_definitions` 仅影响首轮定义题。选择直接回答仍需通过检索证据检查并附引用。其余问题可由路由器选择知识库、图谱检索或回答。重复动作和步数限制会结束规划。流式阶段提示只用于展示，完整回答才写入会话。

模型服务由 `utils/ollama_runtime.py` 在后台尝试预热。检测到 NVIDIA 但只使用 CPU 时，仅在本次新启动的独占实例、仍允许重试等条件下尝试一次重启。已在运行的 Ollama 由原有进程管理。

工具执行的授权由应用负责。`utils/execution.py` 为 18 种只读工具核对注册名，限制并发并记录耗时。调用端使用固定对象，LangChain 校验工具入参。外层等待超时不等于底层工作终止，槽位在底层调用结束后才归还。模型无法直接接收任意终端指令并执行。

### 核心数据流

```mermaid
flowchart LR
    Local["本机 Windows / Linux"] --> I["巡检结果与状态分级"]
    SSH["已配置的 SSH 主机"] --> I
    I --> B["整批事务保存，附批次 ID 与来源"]
    B -->|保存成功| DB[("SQLite")]
    B -->|未保存| Err["503，阻止本进程引用旧批次"]
    B -->|成功后| Dash["最新快照与 720 点趋势"]
    Dash --> SSE["每订阅者有界队列 → SSE 或轮询"]
    DB -->|最近真实批次| RCA["规则诊断、证据关联和可信度"]
    Logs["用户提交的日志与告警"] --> RCA
    Files["经大小与格式校验的上传"] --> Parser["单请求临时目录与解析器"]
    Parser --> KB[("Chroma、BM25 与图谱")]
    KB -->|检索佐证| RCA
    KB -->|引用片段| QA["带上下文限制的回答"]
    RCA -->|按身份写入诊断报告| DB
    QA -->|按身份写入完整问答| DB
```

主程序只需一个进程。`ui/server.py` 保留原接口和组装职责，`ui/routers/` 承担系统、登录和诊断接口，`ui/operations.py` 管理操作授权、会话命名空间和预览。调度、审批、会话占用、实时趋势和指标使用进程内状态。重启后这些状态重建，SQLite 与知识数据保留。未引入微服务、外部队列或额外前端框架。

## 3. RAG 2.0 检索链（第 2~3 周）

```mermaid
flowchart LR
    Q["用户问题"] --> N["查询规范化"]
    N --> B["BM25 检索<br/>jieba 分词"]
    N --> D["Dense 检索<br/>MiniLM 嵌入"]
    B --> R["RRF 融合<br/>+ 去重 / 每文档限流"]
    D --> R
    R --> GATE{"分层证据门"}
    GATE -->|"强单通道<br/>dense≥0.89 或 bm25≥10.25"| C["上下文压缩 + 引用生成"]
    GATE -->|"双通道互证<br/>dense≥0.60 且 bm25≥7.75"| C
    GATE -->|"证据不足"| REJ["明确拒答<br/>（不编造）"]
    C --> ANS["带引用回答<br/>《文档》·第X页·§章节·chunk"]
```

- 阈值由 128 条评测集网格校准、holdout 冻结（`config.yaml → knowledge_base.retrieval.thresholds`）；改动阈值前必须复跑评测。
- 两种预设：`lite`（默认，随绿色版分发）/ `quality`（BGE-M3 + Reranker，模型单独下载）。
- Agent 问答先用检索结果判断是否具备回答条件。无图谱时可直接回答。进入 LangGraph 后，规划步数限制为 1 至 8，流式调用递归上限为 22。对话、检索和图谱分别限制为 4000、12000、3000 个字符。这些字符数不能换算成已计费 Token。

## 4. 智能根因诊断管线（第 4 周）

```mermaid
flowchart LR
    I1["日志文本"] --> EV["事件标准化<br/>IncidentEvent"]
    I2["巡检结果"] --> EV
    I3["告警"] --> EV
    EV --> SIG["规则信号引擎<br/>23 组日志规则 + 巡检/告警检查"]
    SIG --> COR["时间 / 服务关联<br/>多源互证"]
    COR --> KB["知识库检索<br/>HybridRetriever + 引用"]
    KB --> CAND["候选根因排序"]
    CAND --> CHK{"证据验证<br/>≥2 条且 ≥0.6 分？"}
    CHK -->|"是"| REP["诊断报告<br/>根因 · 置信度 · 证据链 · 处置建议"]
    CHK -->|"否"| UNC["明确标注「不确定」"]
```

- **只读**：诊断不执行任何修复动作；报告由 `utils/incident_models.py` 模型层强制校验（证据不足不许出根因、不许强凑）。
- 同一检索引擎、不同场景配置：问答链用冻结阈值；诊断侧放开门（引用召回优先）。
- 接口：`POST /api/v1/incidents/analyze` 等 v1 端点（见 [接口手册](API.md)）；UI 从日志/巡检页一键发起。

## 5. 启动就绪机制（KB 状态机）

- 正常启动会在后台尝试准备 Ollama 和预热知识库，状态从 loading 进入 ready 或 unavailable。保存模型配置会使旧预热结果失效。`--demo` 或 `OA_ENABLE_BACKGROUND_STARTUP=0` 跳过启动时预热。
- `/api/health` 用于存活检查。`/api/ready` 校验数据库连接。知识库的可用性由 `kb_state` 单独说明。页面可见且位于问答、知识库或设置时，每 5 秒刷新一次模型就绪状态。

## 6. 可观测与安全（第 5 周）

中间件栈（starlette「后加 = 更外层」），实际请求顺序：

```text
请求 → RequestContext（request-id）→ Metrics（Prometheus）→ AuthGate（认证/RBAC，回环旁路）→ 路由
```

- 日志：`OA_LOG_FORMAT=json` 输出 JSON Lines（含 request-id、密钥脱敏）；默认 text。
- 指标：`/metrics`（Prometheus 文本格式，手写原语、零新硬依赖）。
- 追踪：`OA_TRACING=1` 启用 OpenTelemetry（未安装 SDK 自动降级 no-op）。
- 认证：Session + PBKDF2 哈希 + 登录限速 + RBAC（admin/viewer）；非回环 + 默认密码 → 拒绝启动（启动安全门禁）。
- 细节与实测见 [docs/SECURITY.md](docs/SECURITY.md)。

## 7. 数据与存储

| 存储 | 位置 | 内容 |
|---|---|---|
| SQLite | `data/oa_ops.db` | 对话历史、巡检批次、诊断报告与所属账号、会话及认证审计 |
| Chroma | `data/chroma_db` | 知识库向量（语义切块，chunk_uid） |
| BM25 索引 | 内存缓存（语料变更自动失效重建） | jieba 分词倒排 |
| 语义图谱 | `data/knowledge_graph/ops-v2.sqlite3` | 默认持久化实体、关系和原文证据，提交成功后更新内存图 |
| 文件 | `data/uploads/` | 上传文档与报错截图 |

表中列出默认路径。配置 `OA_DATA_DIR` 可调整数据根目录。设定客户、项目和环境后，`utils/config.py` 在启动时绑定部署标识，应用库、向量、图谱和上传目录按 `deployments/<摘要>/` 分开。不同部署仍需分别管理进程、端口与文件权限。

默认语义模式在首次建库时读取旧 `nodes.jsonl` 和 `edges.jsonl`，运行期不回写。旧共现关系不参与语义路径推断。`knowledge_base.kg.semantic=false` 使用旧版存储，不能用它恢复新版关系。迁移步骤见[图谱使用与迁移](docs/运维语义图谱.md)。

## 8. 扩展点（开发者）

| 想做什么 | 改哪里 |
|---|---|
| 新增日志故障规则 | `agents/log_analysis_agent.py → FAULT_RULES`（正则 + 建议，纯确定性） |
| 新增诊断信号规则 | `agents/incident_rules.py`（23 组 LOG_RULES + 巡检/告警检查） |
| 新增 API 端点 | `ui/routers/` 扩展路由 → `ui/server.py` 注册；同步 `API.md` 和 `docs/API.md` |
| 调整检索阈值 | `config.yaml → knowledge_base.retrieval.thresholds`（改前先复跑 evals） |
| 新增评测 | `evals/`：语料 → 标注集 / 案例 → 运行器 → 报告 |
| 打包 / 更新绿色版 | `scripts/打包绿色版.bat /isolated`，输出至新的 preview 目录 |

## 9. 工程与质量门

- CI（`.github/workflows/quality.yml`）：quality（Ruff ×2 / Pyright / pytest / 覆盖率 / compileall / JS 语法校验）+ docker-core（镜像构建 + 健康冒烟）。
- 本地等价：`uv sync --locked --dev && uv run pytest --cov && uv run ruff check . && uv run pyright`。
- 测试约定：全离线运行、mock 外部边界、禁外部网络（仅本机回环允许）。
- 版本节奏：每阶段独立分支 + PR（见 CHANGELOG.md 的 v3.0.0「六周工程」）。
