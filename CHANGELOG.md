# 更新日志（CHANGELOG）

本项目按「阶段分支 + PR + CI 门槛」的节奏迭代。**v3.0.0 是六周工程**（工程可信度 → RAG 2.0 → 评测体系 → 根因诊断 → 可观测与安全 → 发布收口）的收口版本，也是本仓库的**首个正式 Release**（此前迭代历史保留在 git tag）。

## 未发布 · 2026-12-25

当前源码的应用版本仍为 3.0.1。本节记录 12 月 15 日之后的变化，旧发行包不包含全部功能。

- 语义图谱以 SQLite 为主存储。新增原文证据、依赖与影响路径查询。客户、项目、环境三项配置共同决定部署范围，切换前请看[升级与恢复](DEPLOYMENT.md)。
- 修复图谱把“该结论不正确”等否定表述误记为因果关系的问题。旧图谱中的因果引用需用原文复核，详见[图谱说明](docs/运维语义图谱.md)。
- 补齐 Docker 构建时遗漏的图谱模块。持续集成会在断网的核心容器中构建并重新打开测试图谱。
- 首轮定义题在检索证据满足条件时可直接生成带引用回答。流式问答可选用 `progress=true` 显示阶段，正文和历史记录分开处理。本机 Ollama 增加预热与 GPU 状态记录。
- Windows 启动入口复用桌面管理窗口，控制台入口为 `scripts/run_full.bat`。依赖安装和模型下载分别准备。启动器不强行结束占用端口的进程。
- 绿色版构建仅接受 `/isolated`。更新和离线脚本在独立目录生成交付文件。检查运行文件清单和私有数据，避免把历史资料复制到应用目录。
- [历史计划和验收资料](docs/archive/README.md)集中归档。现行规则见[接口手册](API.md)和[安全规范](SECURITY.md)。

## 未发布 · 2026-12-15

### 桌面启动与绿色版

- 新增本地服务管理窗口。支持启动进度、取消、最小化和重开工作台。重复启动激活已有窗口，退出时仅停止由当前窗口启动的后端。
- Windows 默认使用系统浏览器。新增 `--isolated-edge` 使用独立配置，源码入口可用 `--project-backend` 将系统 Python 与项目模型环境分开。旧参数 `--shared-edge` 已忽略。
- 修复绿色版遗漏 Tk 的问题。隔离构建检查启动依赖，新增 Windows 进程、管道、窗口和打包回归测试。
- Windows 本地验证 1,004 项通过，覆盖率 82%。详见[工作总结](docs/reports/2026-12-15-desktop-acceptance.md)和[部署说明](DEPLOYMENT.md#windows-desktop)。本次未发布新的二进制发行包。

### 2026-12-14 巡检、问答与部署

- 统一真实巡检入口，支持本机 CPU、内存、磁盘与进程状态。仅显式 simulated 使用模拟数据。真实采集或保存失败时给出错误，阻断错误引用旧批次。
- 登录会话优先于回环直通。对话和诊断报告按账号隔离。增加来源、目标与请求体校验，知识库删除、清空须预览和单次确认。数据库 CLI 口令移出命令行。
- 只读诊断增加工具注册校验、并发与超时边界。问答补齐规划状态、证据拒答、历史预算、重复动作终止和完整轮次事务。模型、工具和请求指标可通过 `/api/v1/metrics` 查看。
- 重整原有八个页面、主题、响应式导航、加载与错误状态。初次打开不自动巡检或建立对话，图谱和命令库延迟加载。新增 `/api/ready` 和只返回模型名称及提供方的 `/api/config/model`。
- 容器显式复制运行文件。绿色版可隔离构建。评测索引按轮次新建，旧评测索引不再自动删除。新增本机端到端脚本、浏览器检查与 API 基准。
- 升级注意账号历史可见范围、确认头、容器配置只读和新增 SQLite 归属表。参见 [部署与恢复](DEPLOYMENT.md)、[优化报告](docs/archive/OPTIMIZATION_REPORT.md)。

## [3.0.1] — 2026-09-19 · 安全补丁

### 安全修复（对 v3.0.0 的完整安全复审闭环）

- **数据库巡检命令注入（高危）**：MySQL / Redis / SQL Server / Oracle 四个执行器由字符串拼接 + `shell=True` 改为 argv 数组 + `shell=False`；本机巡检器（netstat / tasklist / wmic）同步参数化
- **会话权限**：知识库会话的删除 / 重命名从 viewer 白名单移出（归 admin，与安全文档对齐）；新增反向权限测试
- **HTTP 健康检查**：新增 SSRF 防护（云元数据 / 链路本地地址硬阻断、重定向逐跳校验、最多 3 跳）；TLS 证书校验默认开启（`network_diag.tls_verify`，自签内网站点可显式关闭）
- **SSH 主机密钥**：默认 `RejectPolicy` 并加载 known_hosts；仅当显式设置 `inspection.ssh_trust_unknown_hosts: true` 才自动信任未知主机（非安全模式）
- **依赖**：`PyPDF2`（已停止维护）迁移至 `pypdf`；requirements.txt 明确为兼容安装路径（权威锁定 = pyproject + uv.lock）

### 其它

- 版本号统一 3.0.1（代码 / Dockerfile / 启动脚本 / 文档）
- 新增防回潮测试：执行器源码断言不含 `shell=True`
- pytest **945 passed**（927 基线 + 18 条安全新增）；Ruff / Pyright / compileall / uv lock 全绿

## [3.0.0] — 2026-09-19 · OA 智能根因诊断平台

### 新增

- **智能根因诊断（只读）**：日志 / 巡检 / 告警 → 事件标准化 → 规则信号（23 组）→ 知识库互证 → 证据验证排序 → 诊断报告（根因 · 置信度 · 证据链 · 处置建议）；证据不足明确标注「不确定」；不执行任何修复动作
- **`/api/v1` 接口组**：`incidents/analyze`、`incidents/{id}`、`incidents` 列表、`rag/query`、`evals/latest`、`metrics`（Prometheus `/metrics`）
- **RAG 2.0**：BM25 + Dense 混合检索 → RRF 融合 → 分层证据门 → 带引用回答（《文档》·第X页·§章节·chunk）；语义切块；lite / quality 双预设；无证据明确拒答
- **评测体系**：24 篇测试语料 + **128 条标注评测集**（dev/holdout 冻结）+ 指标管线 + 阈值校准 + 自动报告；**35 条根因诊断标准案例**
- **可观测与安全**：结构化 JSON 日志（request-id + 密钥脱敏）、Prometheus 指标、OpenTelemetry 追踪（可选零依赖降级）、Session 登录 + PBKDF2 + 登录限速 + RBAC、启动安全门禁（非回环 + 默认密码 → 拒绝启动）
- **工程**：`pyproject.toml + uv.lock` 锁定依赖、pytest（**927 用例，全离线**）、Ruff / Pyright / pre-commit、GitHub Actions（quality + docker-core 双作业）
- **UI**：日志 / 巡检页「一键根因分析」入口与只读诊断报告弹窗；登录页与会话控件

### 变更

- 知识库问答接入混合检索链（旧纯向量检索保留在评测对照中）
- `/api/health` 增加 `kb_state` / `kb_error`（知识库就绪状态机）
- 巡检 / 日志诊断质量修复：ss 端口解析、Oracle NOARCHIVELOG 误报、cron 死分支、nginx PID 列、内存列、auto 模式诚实失败

### 质量（均为实测数字，报告见 docs/reports/）

- pytest **927 passed**；全库覆盖率 29% → **81%**；Ruff / Pyright / compileall 全绿
- RAG：Recall@5 **74.1% → 94.4%**、引用覆盖率 98.1%、无证据拒答 0 → **75.0%**（dev 84.6%）
- 根因诊断：**Top-1 30/30**、不确定判定 5/5、报告完整性违规 0、平均 198ms/条
- CI 双作业全绿（含 Docker 镜像构建 + 容器健康冒烟）

### 阶段分支 / PR

`chore/quality-baseline` → `feat/hybrid-rag` → `feat/rag-evaluation` → `feat/incident-rca` → `feat/observability-security` → `release/v3.0.0`
（PR #1~#5 堆叠合并，合并提交 `1ae1ec4` ~ `685cfef`）

## [2.5.0] — 2026-08 ~ 09

- 对话历史持久化 + SSE 流式输出 + 知识问答 UI 重构（v2.5.0 主体）
- 桌面版 PyWebView 原生窗口；启动就绪等待（预热状态机 + health 上报 + 跳过按钮）
- 绿色版（PyInstaller）+ **业务代码外置 `app/`**（更新免重打包）+ 离线模型 / 前端资源本地化
- 安全修复：提示词注入防护、命令注入 / 路径穿越、明文 Key；本地命令参数化（`shell=False`）
- provider=ollama 自动拉起 Ollama 服务；诊断工具箱重构；使用小贴士；开发热刷新（`?dev=1`）

## [2.4.1] — 2026-08-04

- 7 项 Bug 修复 + 知识图谱力导向可视化 + LLM 热切换 + Ollama 自启 + 安全增强

## [2.4] — 2026-07-10

- 知识图谱 + Agentic RAG 多步推理 + 多格式文档解析 + Chatbot 多轮对话

## [2.3] — 2026-06

- 实时监控仪表盘 + 运维命令大全（138 条）+ 知识问答命令推荐

## [2.2] — 2026-06-10

- FastAPI + 原生前端架构（下线 Gradio）；知识库拖拽上传恢复 + Docker 文件同步

## [2.1] — 2026-06-09

- 诊断工具箱上线（SSL / 网络 / 数据库 / 安全基线）
