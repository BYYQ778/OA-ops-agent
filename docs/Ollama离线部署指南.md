# Windows 离线知识库问答

按 2026-12-25 源码编写。默认用 Ollama 运行 Qwen3:8b 生成答案，用多语言 MiniLM 在 CPU 上为文档和问题生成向量。离线交付需要分别准备应用依赖、Ollama 及其模型、嵌入权重。以下命令使用 PowerShell。

## 1. 联网机备齐文件

1. 在与目标机架构和 Python 版本相同的 Windows 上准备完整仓库、Git、带 pip 的 Python 3.11–3.13。仓库根目录运行 `.\scripts\打包离线部署包.bat`。成功后取 `dist\offline-时间戳\`，核对 `oa-ops-agent\`、`wheels\` 和 `README.txt`。包内有运行源码、默认配置和控制台入口，不含桌面 EXE、模型、生产配置和业务数据。不要交付 `.partial` 目录。
2. 准备适配目标机的 Ollama 安装包。在独立的准备环境安装并启动 Ollama，确保 CLI 在 PATH，在仓库运行 `.\scripts\setup_ollama.bat`。脚本执行 `ollama pull qwen3:8b` 和 `ollama list`，不会安装 Ollama。只转移所需模型清单和引用的 blobs，保留 `models\manifests`、`models\blobs` 的相对结构。可直接使用只拉取了该模型的专用模型目录。不要复制用户目录、整个 `.ollama` 或密钥。
3. 在已装 RAG 依赖的环境，使用空的专用缓存准备 `sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2`。例如在完整仓库中运行以下命令，示例使用自建的空目录。若已指定其他 Hugging Face 缓存路径，先核对实际落盘位置。

```powershell
uv sync --locked --extra rag
$env:HF_HOME = 'D:\OA-Models\hf'
.\.venv\Scripts\python.exe -c "from sentence_transformers import SentenceTransformer as ST; ST('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', device='cpu')"
```

只携带 `hf\hub\models--sentence-transformers--paraphrase-multilingual-MiniLM-L12-v2`，保留引用、快照和权重文件，确认链接在目标机仍可读取。不要携带令牌。启用了重排、OCR 等可选功能时另备对应依赖和模型。传输前后核对安装包、依赖和模型文件的校验值。

## 2. 内网机安装与启动

在新的安装目录操作。安装 Ollama，将模型放到运行服务的账号所使用的模型目录。已有服务先核对其模型路径和端口，不覆盖现有文件。确认 `ollama list` 包含 `qwen3:8b`。把嵌入缓存按上面的层级放到目标路径。

在离线包的 `oa-ops-agent` 目录打开 PowerShell，按实际位置调整 `HF_HOME`。首次验证用全新数据目录。若已有部署标识，请先核对三项是否成套，参见[运维语义图谱](运维语义图谱.md)。

```powershell
python -m venv env_new
.\env_new\Scripts\python.exe -m pip install --no-index --find-links ..\wheels -r requirements.txt
$env:HF_HOME = 'D:\OA-Models\hf'
$env:HF_HUB_OFFLINE = '1'
$env:TRANSFORMERS_OFFLINE = '1'
$env:OA_DATA_DIR = Join-Path $PWD ('check-' + [guid]::NewGuid())
$env:OA_ENABLE_BACKGROUND_STARTUP = '1'
.\env_new\Scripts\python.exe -c "from sentence_transformers import SentenceTransformer as ST; ST('sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2', device='cpu', local_files_only=True)"
.\scripts\run_full.bat
```

每条命令成功后再继续。变量只在当前终端及其子进程生效，正式部署时固定数据目录并保留离线设置。默认 `config.yaml` 使用 `llm.provider=ollama`、`llm.ollama.base_url=http://127.0.0.1:11434/v1`、`llm.ollama.model=qwen3:8b`。完整源码也可用 `scripts\启动.bat` 或 `scripts\启动桌面版.bat`。`--demo` 和 `OA_ENABLE_BACKGROUND_STARTUP=0` 都会跳过启动预热。

## 3. 断网验收和排障

保持服务运行，在另一个终端检查默认地址。若复用已有 Ollama，请确认 CLI 和应用连接的是同一实例。

```powershell
Invoke-RestMethod http://127.0.0.1:7860/api/ready
ollama ps
(Invoke-RestMethod http://127.0.0.1:11434/api/ps).models | Select-Object name,size_vram,size
```

- **应用就绪**。`status=ready` 表示数据库可用。另看 `kb_state`，`loading` 需等待，`unavailable` 时核对 RAG 依赖、缓存路径和权重完整性，修复后重启。Ollama 预热失败时仍可尝试检索。
- **模型预热**。启动时在后台探测本机回环服务，必要时拉起 Ollama。先请求 `/api/generate` 加载权重并请求保留 15 分钟，再查 `/api/ps`。Qwen3 使用 GPU 或混合加载时还会尝试一次最多生成 1 个 token 的对话。模型列表为空时先确认是否已加载或已空闲卸载。
- **生成很慢**。查看控制台或桌面版 `data/desktop.log` 中的预热记录。对照目标模型的 `size_vram` 和 `size`，前者为零表示 CPU，介于零和总大小之间表示混合，达到总大小表示 GPU，缺字段则无法判断。`nvidia-smi` 只能辅助检查驱动和显存。嵌入模型默认在 CPU 运行，需单独判断。
- **仅用 CPU**。检查显存、驱动及临时目录权限。项目仅为自启子进程设置数据目录下的 `runtime-tmp\ollama`，不改系统临时目录。仅当检测到 NVIDIA、知识库仍在加载、本次新启实例仅加载目标模型且成功卸载后，程序才会尝试重启一次。已有共享服务由其管理员排查，不要按端口终止进程。
- **问答验收**。在隔离实例导入一份无敏感信息的测试文档，提问并核对原文引用，再问文档未涉及的问题，确认无证据时拒答。记录模型名、知识库状态、显存占用和实际回答。更多部署与恢复步骤见[部署指南](../DEPLOYMENT.md)。
