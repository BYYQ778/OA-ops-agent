# 部署、验证和回退

## 1. 选运行方式

| 场景 | 入口 | 前置条件 |
|---|---|---|
| 本机验证 | `python main.py --demo` | 固定回环地址 7860，关闭启动时预热。手动操作仍能触发真实采集 |
| 内网 Web | `python main.py --host 127.0.0.1 --port 7860` | 单个 ASGI 工作进程。共享部署配置登录、TLS 反向代理和外部来源 |
| Windows 绿色版 | 整个新构建目录中的 `OA运维Agent.exe` | 保留同级 `app`、`_internal`。需要可写数据目录和空闲本机端口 |
| 容器 | `docker compose` | Linux 容器引擎、受保护的凭据和数据卷。容器内采集仅代表可见的进程与资源 |

应用内的调度互斥、审批令牌、SSE 订阅、趋势窗口、限流和会话占用都在单个进程中。禁止让多个进程或容器同时操作同一组 SQLite、Chroma 和图谱文件。不同客户分配置、目录与实例运行。

## 2. 源码与依赖

使用 Python 3.11 至 3.13。项目验证环境分别为 Python 3.12 核心开发环境、3.11 模型和打包环境。建议从独立检出目录开始，先审查 `config.yaml`。在新目录中按需选择一条依赖同步命令。

```powershell
uv sync --locked --dev
# 或在需要问答、OCR 和桌面兼容窗口的完整环境中
uv sync --locked --dev --all-extras
```

Windows 使用 `.venv\Scripts\python.exe`，Linux 使用 `.venv/bin/python`。若宿主工具注入其他虚拟环境的 `PYTHONPATH`，在当前终端清空后运行。以下示例只影响当前 PowerShell 进程和子进程。

```powershell
$env:PYTHONPATH = ''
$env:OA_DATA_DIR = Join-Path (Get-Location) 'data-local'
$env:OA_ENABLE_BACKGROUND_STARTUP = '0'
& .\.venv\Scripts\python.exe main.py --demo
```

确认 `http://127.0.0.1:7860/api/health` 可访问后再测试其他接口。配置正常问答前需准备本地嵌入模型和相应依赖。默认模型服务为 Ollama。要启用预热，在新终端正常启动 `main.py`，或将 `OA_ENABLE_BACKGROUND_STARTUP` 设为 `1`。预热可能启动本机 Ollama。使用云模型会向所配置的服务商发送请求，须先确定允许发送的内容。

运行目录的 `.env` 仅供本地受保护配置使用，已有系统环境变量优先。不要覆盖已有文件，避免在命令行输入真实凭据。`OA_DATA_DIR` 隔离 SQLite、应用日志、上传和主要知识数据，配置文件与桌面启动器日志另有路径。请将运行数据置于不会被版本控制或打包的独立目录。

<a id="windows-desktop"></a>

### Windows 桌面启动和白屏排查

在项目根目录打开普通权限 PowerShell。使用新终端，避免继承上面演示环境的 `OA_DATA_DIR` 和 `OA_ENABLE_BACKGROUND_STARTUP=0`。从下列入口中选择一个。

| 场景 | 启动命令 |
|---|---|
| 已准备完整的 `.venv`，使用系统默认浏览器 | `.\.venv\Scripts\pythonw.exe -E -s -X utf8 .\desktop_app.py` |
| 已安装 Edge，希望与个人浏览器分开 | `.\.venv\Scripts\pythonw.exe -E -s -X utf8 .\desktop_app.py --isolated-edge` |
| 已有完整的 `env_new`，系统 Python 管理窗口 | `py -3.11 -E -s -X utf8 .\desktop_app.py --project-backend --isolated-edge` |
| 新构建的绿色版，在解压后的应用目录中启动 | `.\OA运维Agent.exe --isolated-edge` |

第三种方式要求系统 Python 含 Tk，且项目内存在 `env_new\Scripts\pythonw.exe`。快捷方式可将“目标”设为下面的示例，替换两处实际路径，并将“起始位置”设为项目根目录。无需勾选管理员运行。

```text
"<系统 Python 目录>\pythonw.exe" -E -s -X utf8 "<项目目录>\desktop_app.py" --project-backend --isolated-edge
```

`--isolated-edge` 在当前用户的 `%LOCALAPPDATA%\OAOpsAgent\Edge-Desktop` 保存浏览器配置。这个目录可能包含登录会话。不要复制、提交或随包分发。参数不会改变系统默认浏览器，也不会隔离服务端业务数据。未安装 Edge 时去掉该参数即可使用系统默认浏览器。旧的 `--shared-edge` 已忽略。只有显式设置 `OA_DESKTOP_ENGINE=webview` 才会进入兼容模式。

1. **小窗仍在启动**。首次加载模型可能较慢。查看 `data/desktop.log` 和 `data/backend.log`。健康接口返回 200 时知识库仍可能在加载，桌面窗口等待预热结束。状态为 `unavailable` 时工作台仍可打开，需另查模型和依赖。
2. **小窗显示运行中，但没看到网页**。点击“打开工作台”，或手动访问小窗中的本机地址。若手动访问正常，优先检查浏览器配置和启动程序的权限级别。低完整性进程可能无法启动渲染器，建议使用普通用户的可信解释器，保留浏览器沙箱和 Windows 安全设置。
3. **核对页面和数据**。监控总览应能显示，实时连接成功时会出现“SSE 已连接”。登录后查看 `/api/ready` 的 `kb_state` 和 `/api/kb/stats` 的文档数量。新目录首次运行可能是空库。切换源码版和绿色版之前先停止原实例，避免复用同一端口上的服务。
4. **退出与复用**。关闭标签页后仍可从管理窗口重新打开。窗口仅停止自己启动的后端，复用其他健康服务时显示“关闭窗口”。停止前请先保存工作，等待端口释放再启动下一实例。

### 部署范围和旧图谱升级

单人使用旧库时可将下列三项全部留空。需要按部署隔离时，在该实例的环境中同时填写三项并重启。

```dotenv
OA_CUSTOMER=demo
OA_PROJECT=oa
OA_ENVIRONMENT=test
```

只填写一部分会导致启动失败。默认数据根目录为 `data`，也可通过 `OA_DATA_DIR` 指定。启用范围后，应用在根目录的 `deployments/<摘要>/` 下使用独立的 SQLite、Chroma、图谱和上传目录。新范围首次登录看到空库时，先检查系统环境变量和配置文件。恢复之前的三项并重启即可重新访问原范围。不要把不同客户的数据合在一起。

迁移前停服，连同部署标识一起备份完整数据目录。语义图谱默认使用 `knowledge_graph/ops-v2.sqlite3`，旧 JSONL 只在首次建库时读取。仅恢复 JSONL 会丢失后续关系。按[图谱迁移指南](docs/运维语义图谱.md)先在副本中验证文档数量、图谱证据和路径查询，再安排切换。每个实例分别配置访问权限和端口。

## 3. 共享部署检查

1. 设置 `OA_AUTH_ENABLED=1` 和 `OA_AUTH_BYPASS_LOOPBACK=0`，在部署端提供非默认强密码，或为 `auth.users` 的每个账号配置密码摘要。由 `python scripts/hash_password.py` 生成。使用独立的 viewer 日常账户，管理员只处理变更。未配置强凭据时不应绑定非回环地址。
2. Web 服务只绑定回环或受控内网，使用 HTTPS 反向代理。设置 `auth.cookie_secure: true` 和 `OA_PUBLIC_ORIGIN=https://ops.example.com`，实际值仅含协议、主机和可选端口，不能含路径。透传正确 Host，限制开发与文档端点。应用入口 `run_server` 禁用了代理来源头解析，不依赖来访者提供的转发地址授权。共享代理下登录限速可能按代理地址合并。桌面启动器不适合作为共享入口。
3. 使用 `OA_CONFIG_READONLY=1` 禁用 Web 配置写入，按需列出 `security.viewer_targets`。限制服务进程能访问的网络范围。SSH 指纹预先验证，拒绝未知主机。显式选 `ssh` 才能确保只查远端。`auto` 在 SSH 不可用时可改查本机，使用结果前必须核对目标。只允许在授权主机上运行真实巡检。
4. 对 `/api/dashboard/stream` 和 `/api/kb/chat/stream` 关闭反代响应缓冲，允许长连接。仪表盘心跳约 30 秒，代理空闲超时需覆盖心跳和模型首字等待。上传请求总量上限 21 MiB，文档 20 MiB、截图 8 MiB。
5. 先做普通只读请求，再做 viewer 拒绝测试，最后按授权逐项联调。删除和清空只在专用测试实例中验证。不要将真实日志、密钥或未经授权的资料用于测试。

## 4. Docker

`Dockerfile` 的 core 阶段适合服务存活测试，runtime 包含 RAG 和 OCR 依赖。镜像不附带下载后的模型权重、个人凭据或历史报告。`docker-compose.yml` 默认回环发布 7860、挂载 `./data` 和只读 `config.yaml`，限制为 2 核与 2 GiB。该限额需要结合实际语料和 OCR 峰值重新压测。容器的 localhost 仅指本容器，应单独配置可达的模型服务。

先在隔离部署目录准备受保护的环境变量文件与独立数据卷，确保没有其他进程在使用它们。Compose 从同目录 `.env` 注入配置，应用不会在镜像内创建可写模型配置。启动前核实配置文件没有明文秘密。

```powershell
docker compose config --quiet
# 仅在已获授权且引擎可用的目标环境执行
docker compose up -d --build
docker compose ps
docker compose logs --tail 80 oa-ops-agent
```

本轮只验证了 Compose 配置解析。当前宿主的 Docker Linux 引擎管道不可用。Linux 容器的镜像构建、首次启动、资源采集与卷恢复仍需实测。

## 5. 健康、观测与日常处理

| 检查 | 预期与应对 |
|---|---|
| `GET /api/health` | 200 只代表应用存活。检查 `kb_state`，unavailable 时核对模型、依赖、缓存及目录权限 |
| `GET /api/ready` | 使用有效会话，200 表示 SQLite 探测成功。503 时检查卷、空间、文件锁与运行账号 |
| `GET /api/v1/metrics` | 使用认证会话读取 Prometheus 格式。观察 HTTP、模型与工具耗时、调用结果。模型未返回用量时不会估算 Token |
| `OA_LOG_FORMAT=json` | 用响应头 `X-Request-ID` 关联日志。独立检查保留期限、访问权限与脱敏覆盖 |
| `OA_TRACING=1` | 需相应 OpenTelemetry SDK。外部导出端点须另行配置与验证。没有 SDK 时走空实现 |
| 409 / 503 | 先检查巡检状态、审批期限和数据库可用性。失败批次不会被推送为成功。在确认目标后重新采集，避免重复提交 |

本机临时目录曾导致 Chroma 持久化报 SQLite code 14。核对空间与文件权限后，可在单个进程使用一个空的、可写的短路径作为 `TEMP` 和 `TMP`，重启该进程后复测。本次在独立目录成功完成混合检索与根因评测，未修改系统环境变量。不要删除业务向量库来排查。

## 6. 绿色版构建

在具备 PyInstaller 与模型依赖的 `env_new` 环境中运行 `.\scripts\打包绿色版.bat /isolated`。每次生成新的 `dist/preview-*/OA运维Agent/` 和 `build/preview-*/`。构建钩子的数据库、日志和临时目录放在此次 build 目录，防止分析期间导入模块时打开业务库。省略 `/isolated` 会退出并返回错误码 2，已有安装不受影响。

隔离构建会检查 Tk 扩展、Tcl/Tk 启动脚本和部分敏感文件。还要核对 EXE 的 SHA-256、外置 `app`、内置配置与源码。打包会读取项目的 `config.yaml` 和可用的本机模型，构建前必须确认配置是可分发的默认值，复核依赖、字体和模型的分发许可。

保留一份未运行的干净目录，另用副本按上面的完整桌面流程验收。单独运行 `--backend` 只能验证后端。首次启动会生成配置、日志和数据，运行后的副本不得直接外发。预览 EXE 未签名，正式分发前应完成签名与来源校验。

### 选择交付方式

从 Git 工作目录构建。脚本用 Git 文件清单核对运行文件，并纳入本地模型预热模块。若出现未登记文件，先核实用途和内容，尤其是截图和临时脚本。不要为了通过检查而将运行数据加入 Git。

| 需求 | Windows 入口 | 输出与限制 |
|---|---|---|
| 全新绿色版 | `scripts/打包绿色版.bat /isolated` | 独立预览目录。启动器、依赖或内置资源变化时使用此入口 |
| 导出兼容的业务代码 | `scripts/更新绿色版代码.bat` | 新建 `dist/update-*/app/`，包含图谱模块。只在安装副本上验证兼容性，不自动覆盖已安装版本 |
| 为断网环境准备源码和依赖 | `scripts/打包离线部署包.bat` | 在联网构建机的匹配 Python 环境里生成 `dist/offline-*/`，含源码、最小回环配置、安装说明和 wheels。目标机需另备 Python、Ollama、模型与嵌入权重 |

更新和离线导出失败时可能留下 `.partial` 目录，不能用于部署。离线依赖按 `requirements.txt` 构建，与开发用 `uv.lock` 的解析结果可能不同。按包内 `README.txt` 在相同系统架构和 Python 小版本上安装，并在断网环境复测。模型准备见[本地模型指南](docs/Ollama离线部署指南.md)。

## 7. 版本升级与恢复

- 升级前停止调度和服务，等连接退出。备份完整 `data` 或自定义数据目录、配置、受保护的凭据及原应用版本，SQLite 主库和可能存在的 WAL、SHM 文件保持同一时间点。备份保存在受控位置。先在副本上检查完整性并试恢复。
- 当前 SQLite 启动时按需创建 `incident_owners` 和 `idx_incident_owner`，不会删除旧表或批量改写历史报告。旧记录按本机身份保留。新增巡检在 `extra_json` 内记录批次。旧版本可能无法识别新记录所属账号，禁止把新库直接交给旧服务开放给多人。
- 记录升级前的提交、安装包校验值及配置。需要回退时，在独立目录检出已验收的旧提交或版本，恢复升级前同一时间点的配置和数据副本，再验证授权、会话与历史数量。不要重置含有未提交改动的工作目录或直接覆盖原库。
- 应用中清空知识库没有自动逆操作。恢复前由负责人确认恢复点、恢复范围和新增数据的处理方案。先在隔离实例验收，随后安排经批准的切换。
