# OA 智能运维 Agent

> 把 OA 巡检、日志分析、知识库检索和故障诊断放在同一个工作台。可以从一次异常追到对应的巡检批次，查看诊断依据，再由运维人员决定如何处置。
>
> *Local-first OA operations and root cause diagnosis for desktop and web.*

[![Python](https://img.shields.io/badge/python-3.11+-blue.svg)](https://www.python.org/downloads/)
[![License](https://img.shields.io/badge/license-MIT-green.svg)](LICENSE)
[![Quality](https://github.com/BYYQ778/OA-ops-agent/actions/workflows/quality.yml/badge.svg)](https://github.com/BYYQ778/OA-ops-agent/actions/workflows/quality.yml)
[![Release](https://img.shields.io/github/v/release/BYYQ778/OA-ops-agent?label=release)](https://github.com/BYYQ778/OA-ops-agent/releases)

**2026-12-25 · 源码更新**　新增运维语义图谱、按部署分库、首轮定义题快速回答和流式进度。图谱会检查原文中对因果关系的否定，Docker 核心镜像和完整镜像均包含图谱模块。应用版本仍为 v3.0.1，历史安装包不包含这些更新。

[图谱使用与迁移](docs/运维语义图谱.md) · [图谱验收记录](docs/语义图谱验收报告.md) · [变更历史](CHANGELOG.md)

[12 月 25 日整理与验收](docs/reports/2026-12-25-maintenance.md) · [部署与回退](DEPLOYMENT.md) · [安全边界](SECURITY.md) · [接口表](API.md)

![演示：导入运维文档 → 带引用问答 → 一键根因诊断](docs/assets/demo.gif)

*上图为旧版界面演示 GIF；完整 74 秒演示视频（含巡检与指标页）见 [docs/assets/demo.mp4](docs/assets/demo.mp4)*

---

## 30 秒了解

**解决什么问题？** 中小企业的 OA 系统（Tomcat + MySQL/Oracle/SQL Server 那套）日常出故障时，往往没有专业监控栈：排查靠人肉翻日志、查文档、凭经验。本项目把「**巡检 → 日志/告警 → 知识库 → 根因诊断**」串成一条自动化链路：

- 每条结论**必须带证据**（规则信号 + 知识库引用），证据不足时明确标注「不确定」，**禁止凭空猜根因**；
- 诊断**只读**：只给分析和建议，不自动执行修复命令；
- 本地模型和嵌入权重准备好后可在本机问答。使用云端模型前请确认允许发送的数据范围。

**核心能力**

| 能力 | 说明 |
|---|---|
| 🧠 **智能根因诊断** | 日志/巡检/告警 → 标准化事件 → 知识库互证 → 根因 + 置信度 + 证据链 + 处置建议；日志/巡检页「一键根因分析」 |
| 📚 **RAG 2.0 知识库问答** | BM25 + Dense 混合检索 → RRF 融合 → 分层证据门 → 带引用回答（精确到《文档》·章节·chunk）；无证据明确拒答；Agentic RAG 多步推理 |
| **运维语义图谱** | 按实体和关系查询依赖、潜在原因与处理措施，回到原文核对证据。历史共现只供浏览 |
| 🔍 **实时监控仪表盘** | 六项本机检查卡片、Chart.js 趋势图、告警和巡检动态。通过 SSE 接收新采样，断流时转为轮询 |
| 🩺 **巡检监控** | 本机端口、服务、CPU、磁盘和内存检测，支持 local、ssh、auto 及显式 simulated，定时调度 + 历史查询 + AI 报告 |
| 📋 **日志分析** | 14 类常见故障正则规则（502/503/OOM/磁盘满/Oracle 表空间/SQLServer 事务日志满等）纯确定性分析（不依赖 LLM）；支持上传报错截图 OCR 识别 |
| 🛠 **诊断工具箱** | SSL 证书检测、网络诊断（Ping/端口/DNS/路由/HTTP）、数据库巡检（MySQL/MSSQL/Oracle/Redis）、安全基线审计 |
| 📈 **可观测与安全** | 结构化 JSON 日志（request-id + 密钥脱敏）、Prometheus 指标、OpenTelemetry 追踪（可选零依赖降级）、Session 登录 + RBAC + 启动安全门禁 |

**架构一览**（详版见 [ARCHITECTURE.md](ARCHITECTURE.md)）：

```mermaid
flowchart LR
    subgraph IN["输入"]
        A1["巡检结果"]
        A2["日志 / 报错截图"]
        A3["上传文档 / 告警"]
    end
    subgraph CORE["本地处理链（离线可用）"]
        B1["规则信号引擎<br/>故障模式识别"]
        B2["RAG 2.0 检索<br/>BM25 + Dense + RRF"]
        B3["根因诊断管线<br/>互证 · 证据排序 · 只读"]
    end
    subgraph OUT["输出"]
        C1["带引用回答"]
        C2["诊断报告<br/>根因 · 置信度 · 证据链 · 建议"]
    end
    A1 --> B1
    A2 --> B1
    A2 --> B2
    A3 --> B2
    B1 --> B3
    B2 --> B3
    B2 --> C1
    B3 --> C2
```

## 历史发布版评测

以下数据与演示来自原发布版，见 `docs/reports/`。12 月 14 至 15 日的实测结果和局限见[历史优化报告](docs/archive/OPTIMIZATION_REPORT.md)。

### RAG 2.0 vs 旧版（128 条标注评测集 · 同一语料 / 同一硬件 / 同一嵌入模型）

| 指标 | 旧版（纯向量） | 新版（混合检索） | Δ |
|---|---|---|---|
| **Recall@5** | 74.1% | **94.4%** | +20.4pp |
| MRR | 0.609 | 0.807 | +0.198 |
| NDCG@5 | 0.639 | 0.841 | +0.203 |
| 引用覆盖率 | 74.1% | **98.1%** | +24.0pp |
| 引用准确率 | 48.1% | 76.9% | +28.8pp |
| 无证据拒答率 | 0.0% | **75.0%**（dev 84.6%） | +75.0pp |
| 误拒率（可回答） | 0.0% | 3.7% | +3.7pp |

![RAG 核心指标对比](docs/reports/assets/rag-metrics-compare.png)

LLM 端到端子集（30 题真实 Agent 跑）：系统级无证据拒答率 **100%**、工具选择 100%、失败率 0%。
完整口径与复现命令：[docs/reports/rag-eval-report.md](docs/reports/rag-eval-report.md)

### 智能根因诊断（35 条标准案例）

| 验收标准 | 实测 |
|---|---|
| 案例 ≥30 条 | 35 条（dev 25 / holdout 10） |
| Top-1 根因准确率 ≥80% | **30/30 = 100%** |
| 报告含根因+置信度+≥2 证据+建议 | 完整性违规 **0** |
| 证据不足标「不确定」 | 5/5 正确 |
| 平均判定耗时 | 198ms/案例 |

口径声明（合成案例集，非生产数据）与改进路径：[docs/reports/incident-rca-report.md](docs/reports/incident-rca-report.md)

### 根因诊断长什么样（真实案例 c003 · 评测实跑）

**输入**（多源信号，来自标准案例集）：

```text
[日志] 2026-09-18 10:02:11 [ERROR] No space left on device - /var/log/messages
[日志] 2026-09-18 10:02:30 [WARN]  log rotate skipped: disk full
[日志] 2026-09-18 10:02:45 [INFO]  系统进入只读模式
[巡检] [告警] /var: 使用率 94% (超过阈值85%)
```

**输出**（诊断报告摘要）：

```text
根因：磁盘写满（disk_full）      Top-1 命中 ✓
证据链：6 条 —— 3 条规则信号（多源互证）+ 3 条知识库引用
判定耗时：171ms（全流程确定性，零 LLM）
建议：处置步骤与引用来自知识库（日志轮转检查 / 大文件清理 / 扩容或迁移数据目录），随报告一并给出
```

> 在「日志分析」或「巡检」页面点击「**一键根因分析**」即可复现；接口见下文 API 快速索引。

### 本地验收记录

| 项 | 实测 |
|---|---|
| Windows 回归（12 月 25 日） | **1,162 项通过**，0 项跳过，1 条上游弃用警告。包含旧图谱因果复核及容器源码清单测试 |
| 覆盖率（12 月 25 日） | **84%**，统计 `agents`、`knowledge_graph`、`ui` 和 `utils` 的语句和分支 |
| 工作台（12 月 15 日） | 在 1440 和 390 像素宽度下切换 8 个页面，未发现脚本异常或整页横向溢出 |
| Windows 实机（12 月 15 日） | 源码快捷方式和绿色版均显示监控总览及实时连接。退出后本机端口释放 |
| 持续集成 | [查看当前提交的代码检查和容器测试](https://github.com/BYYQ778/OA-ops-agent/actions/workflows/quality.yml) |

## 快速开始

本机资源采集和规则分析无需模型密钥。问答需要可用的知识库依赖、嵌入权重和模型服务，默认使用本地 Ollama。仅测试服务时，使用 `python main.py --demo`。

### 方式一：Windows 绿色版

历史安装包见 [Releases](https://github.com/BYYQ778/OA-ops-agent/releases)。体验新版管理窗口请使用当前源码或按[隔离构建说明](DEPLOYMENT.md#6-绿色版构建)自行打包。

- 双击 `OA运维Agent.exe`，无需另装 Python。新版默认调用系统浏览器，使用 OA 专用 Edge 可运行 `.\OA运维Agent.exe --isolated-edge`。
- 嵌入与 OCR 取决于随包模型和后端。生成式问答还需要配置模型服务。
- 保留 exe、`app/` 和 `_internal/` 的完整目录。当前源码构建推荐使用 `scripts\打包绿色版.bat /isolated`。
- 数据默认保存在 exe 同目录 `data/`，自定义目录和分库见[部署手册](DEPLOYMENT.md)，含运行数据或密钥的目录不得直接外发

### 方式二：Windows 一键启动（源码）

准备好 Python 3.11–3.13、Tk 和项目依赖后，双击 `scripts/启动.bat` 打开本地服务窗口与默认浏览器。需要控制台时使用 `scripts/run_full.bat`，随后访问 `http://127.0.0.1:7860`。脚本优先选择 `env_new`，其次使用 `.venv`，最后尝试 PATH 中的 Python。

启动时不自动安装依赖或拉取模型，也不会强行停止占用端口的进程。使用本地问答前请安装 Ollama，按需运行 `scripts/setup_ollama.bat` 下载默认模型，并准备嵌入权重。参见[离线部署步骤](docs/Ollama离线部署指南.md)。

也可以手动准备环境并启动 Web 服务。

```bash
git clone https://github.com/BYYQ778/OA-ops-agent.git
cd oa-ops-agent
pip install -r requirements.txt
python main.py          # 启动后访问 http://127.0.0.1:7860
```

### 方式三：桌面版（从源码运行）

在配有 Tk 和项目依赖的 Python 环境中运行 `python desktop_app.py`。已有 `env_new` 环境时，也可以使用 `scripts/启动桌面版.bat`。

需要把本地服务和浏览器分开管理时，保留“本地服务”窗口即可。最小化或关闭网页后，点击“打开工作台”可重新进入。结束工作时点击“退出服务”。重复启动会激活原窗口。

如遇 Edge 白屏或浏览器权限冲突，参见[专用配置与排查步骤](DEPLOYMENT.md#windows-desktop)。不需要管理员权限。

### 方式四：Docker

先按 [部署说明](DEPLOYMENT.md) 配置管理员凭据和独立数据卷。执行 `docker compose config --quiet` 检查配置，获准部署后执行 `docker compose up -d --build`。

### 想用云端大模型？

默认本地 Ollama。想用 DeepSeek：复制 `.env.example` 为 `.env` 填入 `OA_LLM_API_KEY=sk-...`，再把 `config.yaml` 的 `llm.provider` 改为 `deepseek` 即可。

### 演示启动（回环地址，关闭后台预热）

```bash
python main.py --demo
```

此模式启动在 `127.0.0.1:7860`，不会自动预热知识库。手动操作仍按实际配置运行。只有 `inspection.mode: simulated` 会使用明确标记的模拟巡检。

### 本地开发与验证

项目使用 `pyproject.toml + uv.lock` 锁定依赖（CI 与本地一致）：

```bash
uv sync --locked --dev              # core + 开发工具（CI 默认）
uv sync --locked --all-extras --dev # 完整源码环境（RAG + OCR + 桌面）

uv run pytest --cov --cov-report=term-missing   # 以本机输出为准
uv run ruff check . && uv run pyright
uv run pre-commit run --all-files
```

- `python scripts/check_local_inspection.py` 在临时库中验证真实本机采集、重复请求、SSE 和诊断回读。
- `python scripts/benchmark_api.py` 复测进程内接口和初始资源体积。
- 使用装有 Playwright 的解释器执行 `python scripts/check_workspace_ui.py .venv/Scripts/python.exe <输出目录>`，Windows 还需要 Edge。截图目录请另选空目录。

测试和轻量容器可设置 `OA_ENABLE_BACKGROUND_STARTUP=0`（跳过启动探测/预热）；`OA_DATA_DIR` 可隔离数据目录。

## API 快速索引

- **v1 诊断接口**：`POST /api/v1/incidents/analyze`（提交日志/巡检/告警 → 诊断报告）、`GET /api/v1/incidents/{incident_id}`、`POST /api/v1/rag/query`（结构化检索）、`GET /api/v1/evals/latest`、`GET /api/v1/metrics`（Prometheus）
- **兼容接口**：知识库 `/api/kb/*`（16 个：导入/删除/问答/流式/对话历史/批量）、巡检 `/api/inspect/*`、日志 `/api/log/*`、监控 `/api/dashboard/*`、诊断工具（`/api/ssl` `/api/net` `/api/db` `/api/sec`）等，共 **66 个 API 操作**，另有 2 个页面
- 完整交互式文档：启动后访问 `http://127.0.0.1:7860/docs`（FastAPI Swagger UI）；[接口与角色表](API.md) 包含 `GET /api/ready` 和知识库删除、清空所需的两步确认流程

## 配置

### 巡检模式

```yaml
inspection:
  mode: local          # local | ssh | simulated | auto
```

| 模式 | 说明 |
|------|------|
| `local` | Windows 或 Linux 本机检测。容器内仅代表进程可见范围 |
| `ssh` | 远程 Linux 服务器（paramiko） |
| `simulated` | 随机模拟数据，无需外部依赖 |
| `auto` | 优先 SSH，全部失败或无目标时尝试本机。两者都不可用时明确失败，检查报告中的实际目标 |

### 知识库与 RAG 2.0

```yaml
knowledge_base:
  # RAG 2.0 混合检索（BM25 + Dense + RRF，证据不足明确拒答）
  retrieval:
    mode: lite                 # lite（默认，随绿色版分发）| quality（BGE-M3 + Reranker，模型单独下载）
    hybrid_enabled: true
    final_top_k: 5
    thresholds:
      # 由 128 条评测集校准、holdout 冻结（第 3 周）——分层证据门
      min_dense_similarity: 0.89    # 单通道强证据
      min_bm25_score: 10.25
      joint_dense_similarity: 0.60  # 双通道互证
      joint_bm25_score: 7.75
  chunking:
    strategy: semantic          # 标题/段落/页级语义切块（fixed 为旧固定字符切块）
  agentic_rag:
    enabled: true               # LangGraph ReAct 多步推理
    fast_definitions: true      # 首轮定义题命中高排名原文后可跳过规划
    max_reasoning_steps: 5
  kg:
    enabled: true
    semantic: true              # 语义图谱，持久化到 ops-v2.sqlite3
    graph_search: true          # 只有原文证据通过门槛才参与辅助排序
```

### LLM 后端

```yaml
llm:
  provider: ollama           # ollama（默认，离线）| deepseek | qwen | openai
  ollama:
    model: qwen3:8b
```

### 环境变量（.env）

| 变量 | 说明 | 默认值 |
|------|------|--------|
| `OA_LLM_API_KEY` | DeepSeek / 千问 / OpenAI API Key | — |
| `OA_AUTH_PASSWORD` | Web 登录密码（**非回环部署必须设置非默认值，否则拒绝启动**） | （空，本机回环免登录） |
| `OA_LOG_FORMAT` | 日志格式：`text` / `json`（JSON Lines，含 request-id） | `text` |
| `OA_TRACING` | 启用 OpenTelemetry 追踪（需 `pip install opentelemetry-sdk`，未装自动降级） | 关闭 |
| `OA_CONFIG_READONLY` | 拒绝通过 Web 保存模型配置 | 容器为 1 |
| `OA_CUSTOMER` / `OA_PROJECT` / `OA_ENVIRONMENT` | 三项同填或同空，修改后重启。新范围首次打开是独立空库 | 默认留空 |
| `OA_PUBLIC_ORIGIN` | 反向代理对外的唯一完整来源，含协议和非默认端口 | 未设置时按请求来源校验 |
| `OA_AUTH_BYPASS_LOOPBACK` | 回环直通，共享环境设为 0 | 桌面为 1，容器为 0 |
| `OA_SSH_PASSWORD` | SSH 巡检密码 | — |
| `OA_EMAIL_USER` / `OA_EMAIL_PASSWORD` | 告警邮箱 / SMTP 授权码 | — |

> 密钥通过部署环境或受保护的 `.env` 提供；`config.yaml` 只允许 `${VAR:}` 占位引用，分发前复核配置和模型来源。

## 目录结构（关键部分）

```
oa-ops-agent/
├── main.py                    # 入口（--demo / --cli / --port）
├── desktop_app.py             # 本地服务窗口、浏览器启动和后端子进程
├── oa_agent.spec              # PyInstaller 打包配置（绿色版）
├── config.yaml                # 主配置
├── agents/                    # 领域 Agent 与确定性诊断模块
│   ├── incident_agent.py      #   根因诊断管线（只读）
│   ├── incident_rules.py      #   23 类信号规则（日志/巡检/告警）
│   ├── incident_kb.py         #   知识库适配器（引用进证据链）
│   ├── knowledge_agent.py     #   RAG 2.0 问答 + Agentic RAG
│   ├── inspection_real.py     #   真实巡检（Local/SSH）
│   ├── log_analysis_agent.py  #   日志分析（纯正则规则库）
│   └── ...                    #   SSL/网络/数据库/安全基线/AI 报告
├── utils/                     # 配置、存储、检索、执行与观测基础设施
│   ├── bm25.py / retrieval.py #   BM25 / RRF 混合检索 / 分层证据门
│   ├── chunking.py            #   语义切块
│   ├── structured.py          #   Pydantic 结构化路由
│   ├── incident_models.py     #   事件/证据/诊断报告数据模型
│   ├── metrics.py             #   Prometheus 指标原语
│   └── ...                    #   配置/数据库/调度/解析/OCR/知识图谱
├── knowledge_graph/           # 语义抽取、关系校验、SQLite 存储与路径检索
├── ui/
│   ├── server.py              # FastAPI 主服务
│   ├── routers/               # 系统、认证和故障诊断路由
│   ├── operations.py          # 账号隔离、诊断目标范围和操作预览
│   ├── templates/index.html   # 纯 HTML/CSS/JS 前端（无框架）
│   └── static/                # 工作台及监控脚本 / 样式 / 本地图表库
├── evals/                     # 评测体系（语料 24 篇 + 128 条标注集 + 35 案例 + 运行器）
├── tests/                     # pytest 单元、接口、隔离与回归测试
└── docs/                      # 文档（架构/变更/API/安全/评测报告，见下）
```

## 技术栈

| 组件 | 用途 |
|------|------|
| FastAPI + Uvicorn | Web 服务端（66 个 API 操作，SSE 流式） |
| LangChain / LangGraph | Agent 编排、Agentic RAG 多步推理 |
| Chroma + BM25(jieba) | 向量 + 关键词混合检索（RRF 融合） |
| sentence-transformers | 文档嵌入（paraphrase-multilingual-MiniLM-L12-v2） |
| NetworkX + SQLite | 图谱查询、证据定位与持久化 |
| SQLite | 数据持久化（会话/巡检/诊断/审计） |
| Ollama / DeepSeek | LLM 双轨（本地离线优先 / 云端可选） |
| Tkinter + PyInstaller | 本地服务管理和绿色版分发，可选 PyWebView 兼容模式 |
| OpenTelemetry / Prometheus | 可观测性（可选依赖，自动降级） |

## 常见问题

**Q: 需要付费吗？需要 API Key 吗？**
A: 本机规则分析无需密钥。默认问答后端是 Ollama，需要准备本地模型。调用云端服务可能产生费用。

**Q: 根因诊断需要大模型吗？会不会乱猜？**
A: 不依赖 LLM。候选根因来自**规则信号 + 知识库引用**的确定性管线，报告强制携带证据链（≥2 条），证据不足时明确标注「不确定」；且只读——不会自动执行任何修复命令。

**Q: 登录认证怎么工作？部署到局域网/公网要注意什么？**
A: 单人本机默认在来源和 Host 均为回环、且没有会话令牌时直通。共享部署关闭回环直通。远端访问受保护功能必须登录（`.env` 的 `OA_AUTH_PASSWORD`，或 `config.yaml` 的 `auth.users` 配置多用户 + `admin/viewer` 角色，密码哈希用 `python scripts/hash_password.py` 生成）。绑定 `0.0.0.0` 等非回环地址时未设置非默认密码会**拒绝启动**（启动安全门禁）。HTTPS 部署把 `auth.cookie_secure` 设为 `true`。细节见[安全边界与操作授权](SECURITY.md)。

**Q: 启动后页面空白或加载慢？**
A: 先看小窗是否仍在加载知识库。若显示运行中，点击“打开工作台”或在浏览器中输入窗口显示的地址。看到“监控总览”和“SSE 已连接”后，再检查知识库状态。加载中、知识库不可用和浏览器未打开的处理方法见[部署指南](DEPLOYMENT.md#windows-desktop)。

**Q: 巡检显示"模拟数据"？**
A: 在 `config.yaml` 将 `inspection.mode` 改为 `local`（本机）或 `ssh`（远程）。

**Q: 可以部署到 Linux 服务器吗？**
A: 可以。安装 Python 3.11 至 3.13，按需安装 Ollama；巡检用 `ssh` 模式指向目标主机。Docker 方式已提供。

## 文档索引

| 文档 | 内容 |
|---|---|
| [ARCHITECTURE.md](ARCHITECTURE.md) | 架构与数据流（三形态 / 双进程 / RAG 链 / RCA 管线 / 观测与安全） |
| [CHANGELOG.md](CHANGELOG.md) | 版本和未发布变更 |
| [12 月 15 日桌面验收](docs/reports/2026-12-15-desktop-acceptance.md) | 桌面启动修复、工作台更新、验证结果及限制 |
| [接口手册](API.md) · [调用示例](docs/API.md) | 路由、权限、请求和响应 |
| [安全规范](SECURITY.md) · [部署手册](DEPLOYMENT.md) | 账号、操作授权、升级与恢复 |
| [图谱操作与迁移](docs/运维语义图谱.md) · [验收报告](docs/语义图谱验收报告.md) | 部署范围、实体查询和迁移验证 |
| [历史档案](docs/archive/README.md) | 历次开发计划、优化报告和旧版接口、安全记录 |
| [docs/reports/rag-eval-report.md](docs/reports/rag-eval-report.md) | RAG 评测报告（新旧对比 + 阈值校准） |
| [docs/reports/incident-rca-report.md](docs/reports/incident-rca-report.md) | 根因诊断评测报告（35 案例） |
| [docs/reports/week5-security-observability-report.md](docs/reports/week5-security-observability-report.md) | 可观测性与安全实测报告 |
| [docs/Ollama离线部署指南.md](docs/Ollama离线部署指南.md) | 内网/离线环境部署 |

## License

MIT
