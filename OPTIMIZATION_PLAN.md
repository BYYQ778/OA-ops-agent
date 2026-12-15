# OA 运维助手优化清单

2026-12-14 至 15 日 · 基线 `be7dfa0`。保留历史数据及本地改动，在独立环境验证。范围不含生产主机。

## 阶段与依赖

1. 已扫描源码、脚本、测试、配置、依赖、文档与表结构。Python 3.12.13，原有 950 项中 949 通过。文件日志轮转用例失败。仅检查 .env 键名及业务库结构。
2. 目标架构沿用单进程 FastAPI + SQLite + LangGraph。请求先认证并确定用户，再经操作策略与并发控制进入只读工具或知识库。模型无 Shell。持久化和证据验证独立于生成。保留 8 个页面及原生前端。
3. 先修 P0 安全与真实性。
4. 再处理数据库、会话、并发与调度。
5. 在这些边界内改进检索、规划、证据、降级和模型调用。
6. 以回退标签保护界面变更，完善监控、问答、诊断、设置、审批和移动端。
7. 复测首屏、接口、SSE、日志、指标。
8. 离线全量、并发、浏览器和静态检查。
9. 交付部署说明和隔离构建，核对接口与文档。
10. 复审差异、回退点、外部依赖与验收限制。

## 风险清单

|编号|优先级|待处理问题|验收依据|
|---|---|---|---|
|S1|P0|对话及诊断缺少用户隔离，回环写操作未校验来源|双账号、历史记录、跨站请求|
|S2|P0|密钥经命令行传递，配置写入及热切换可能污染文件|参数、配置往返、脱敏和失败回退测试|
|S3|P0|实际巡检失败后混入模拟结果，最近记录混用多批|失败无随机入库、来源限定|
|S4|P0|知识库清空及删除缺少服务端二次确认，上传共享路径|单次、时效、目标绑定及并发测试|
|B1|P1|同步操作阻塞请求，手动与定时任务可重叠，队列跨线程写入|并发、断连和争用检查|
|B2|P1|历史读到最早 200 条，消息写两次，预览过大|长会话、事务失败测试与响应大小|
|A1|P1|路由状态字段缺失，重复决策、上下文丢失、拒答不确定|离线图执行与证据测试|
|A2|P1|模型预算与耗时缺少边界，异常文本泄露|预算、错误处理与统计|
|U1|P1|固定桌面布局、反馈丢失、断流和错误状态不明确|桌面与窄屏交互检查|
|O1|P1|日志目录未隔离，模型与工具观测薄弱|真实文件、指标、追踪|
|F1|P2|首页同步加载图谱与命令库，高频知识库和调度轮询（开发热刷新原本仅 dev=1 启用）|资源字节与请求数|
|D1|P2|打包覆盖现有目录，容器上下文包含运行时文件|隔离目录、部署校验|
|U2|P3|颜色、字号、焦点和空状态不一致|主题和可访问性核对|

缺少真实授权目标时不扩展远端控制、Kubernetes 写入和任意命令执行。保留现有命令查阅功能。

## 实施记录

- 阶段三已验证 S1–S4 的核心路径。改动涉及 ui/middleware.py、ui/operations.py、ui/server.py、ui/routers/incidents.py、两个模板、utils/config.py、security.py、logger.py、database.py、dashboard.py、agents/db_inspector.py、inspection_agent.py、inspection_real.py、main.py 和相关测试。432 项通过，含双账号、审批重放、失败回退、真实临时数据库和文件日志。原测试中要求随机回退及命令行密码的断言已按新行为改写。尚未连接外部系统。
- 阶段四已验证 B1、B2。ui/server.py、utils/database.py、dashboard.py、scheduler.py、agents/knowledge_agent.py 及相关测试。185 项通过。线程池隔离慢调用，任务防重入，SSE 跨线程投递，完整问答按事务提交，历史截取最近窗口。Windows 事件循环的 socketpair 测试仅放行回环。并发协调目前限定单进程。
- 阶段五已验证 A1、A2 核心路径。agents/knowledge_agent.py、ai_reporter.py、incident_agent.py、db_inspector.py、log_analysis_agent.py、utils/execution.py、prompt_safety.py、ui/server.py 和 incidents 路由。340 项通过，包括真实 LangGraph 图与受控模型响应。未对在线模型作质量或费用承诺。
- 阶段六已验证 U1、U2 的桌面与移动主流程。ui/templates、ui/static/style.css、dashboard.js、workspace.js、ui/server.py、scripts/check_workspace_ui.py。55 项接口测试通过。Edge 1440/390 像素八页切换、日志分析通过。修正暗色标题和测试服务退出。问答生成、外部诊断与所有设备的视觉验收仍需真实环境。

- 阶段七已验证 O1、F1 的主要改动。涉及 `ui/middleware.py`、`ui/operations.py`、`ui/server.py`、`ui/routers/system.py`、`utils/database.py`、`utils/dashboard.py` 和 `scripts/benchmark_api.py`。136 项定向测试通过。三轮交替对照显示，首次请求的未压缩本地资源从 899664 字节减到 363355 字节。历史和会话接口延迟上升，详见 [报告](OPTIMIZATION_REPORT.md)。
- 阶段八增加 `utils/host_metrics.py`、`utils/inspection_status.py`、`scripts/check_local_inspection.py` 和相关测试。Windows 本机六项采集、SSE、入库、重复提交与规则诊断回读通过。对 35 个故障案例、128 个检索问题重新评测。Linux 仅做解析器夹具测试，模型生成与生产负载待测。
- 阶段九已实施 D1。`Dockerfile`、`.dockerignore`、`docker-compose.yml`、`.github/workflows/quality.yml`、`scripts/build_portable.py`、`scripts/打包绿色版.bat` 和根目录八份文档均已更新。修正默认 YAML 数组中的邮箱占位符。`evals/pipelines.py`、`evals/runner.py`、`scripts/run_eval.py`、`scripts/run_llm_subset.py`、`scripts/run_incident_eval.py` 改为独立建库，不再递归删除给定目录。Compose 配置解析通过，实际容器待验收。
- 阶段十复审修复巡检保存失败仍可引用旧记录、Java 进程被当作应用可用、回环过期会话、SSH 错误回显与构建进程读写工作区数据库。涉及 `agents/inspection_agent.py`、`agents/inspection_real.py`、`ui/routers/auth.py`、`ui/routers/incidents.py`、`ui/operations.py`、`ui/server.py`、`tests/test_portable_build.py`、`tests/test_execution_boundaries.py` 等。最终离线测试 985 项通过，1 条上游弃用警告。Ruff、Pyright、编译、JS 语法、浏览器及差异检查通过。已核实原启动器、原启动器测试和共享生成区未被改写。

## 12 月 15 日桌面验收

完成本地服务窗口、独立浏览器配置、源码解释器分工和绿色版 Tk 运行文件检查。已实际验证自动打开、重复启动、手动重开、正常退出和端口释放。Windows 回归共 1,004 项通过。参见[工作总结](docs/reports/2026-12-15-desktop-acceptance.md)。

## 分级复审与剩余任务

“已验证”限定为本工作树的本地环境，不能作为外部环境的上线批准。

|优先级|范围与进度|下一步和验收依据|
|---|---|---|
|P0|S1、S2、S3、S4 已修复并有回归。追加修复索引目录误删风险及旧批次误用|生产试点前核对真实 IAM、SSH 指纹、最小权限账户、秘密存储和备份恢复。尚未获准变更这些配置|
|P1|B1、B2、A1、A2、O1 核心路径通过。单进程保护有效|做真实模型首字、生成、费用与断流测试。检索无证据问题 20 题中 5 题没有拒答。需要独立负样本复核门槛|
|P1|U1 已验证八页导航、日志提交、主题和两种宽度|补充读屏、键盘、真实长对话和多浏览器操作测试。配置写入与知识库变更需要单独测试环境|
|P1|高风险知识库操作完成同一管理员二次确认，其他写操作按角色控制|若进入共享生产，扩展审批与可恢复变更范围、外置审计，确认调度与锁的故障恢复语义|
|P1|新增 Windows 真实指标、Linux 资源适配|在 Linux 宿主和容器分别确认 procfs、挂载点和容器资源视图。Java 进程数不能确认 OA 服务可用|
|P2|F1 资源任务和 D1 已实施|继续测并发、冷启动和长连接稳定性。镜像构建、Docker 健康检查、目标机绿色版 OCR 与桌面交互待验收|
|P2|接口和工具边界已收敛，兼容层仍较大|按业务拆分剩余 `ui/server.py` 和 `agents/knowledge_agent.py`，逐接口对照历史行为和响应结构|
|P3|U2 已完成主题、焦点、间距、状态和图表统一|后续结合真实运维人员任务完成时间评审信息密度，避免新增没有数据源的页面|
