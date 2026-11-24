# EduPloit

面向课程学习、算法竞赛和文献阅读的个性化学习系统。当前提供独立的初始画像 Demo。[技术栈与部署架构](docs/技术栈与部署架构.md) · [开发计划](docs/开发计划.md)

## 初始画像 Demo

账号、登录会话、建档问答、个人画像、小测和课程对话保存在 Docker 中的 PostgreSQL。后端重启后可以继续使用原账号。接入数据库前仅保存在进程内存里的账号需要重新注册。

首次运行先按下方的「完整开发环境与数据服务」配置 `.env` 和 Python 依赖。然后从项目根目录运行：

```powershell
docker compose up -d --wait
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1
```

在另一终端从项目根目录启动前端。如果使用项目内的 Node.js，先加载当前终端的 PATH。

```powershell
if (Test-Path -LiteralPath '.tools/node-path.txt') {
    $projectNodePath = (Get-Content -LiteralPath '.tools/node-path.txt' -Raw).Trim()
    $env:Path = "$projectNodePath;$env:Path"
}
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run dev
```

打开[画像 Demo](http://127.0.0.1:5173/)，创建测试账号并登录。第一次建档的每轮可选择、用自己的话回答或跳过，完成后进入「个人信息」。再次登录时会恢复未完成访谈或直接展示已保存的画像。「课程学习」支持问答、历史回看和基础小测。「智能体工具 → 课程辅导智能体」支持基于 PNG、JPG、WebP、PDF、DOCX 和 PPTX 附件提问。[个人画像页面设计](docs/个人画像页面设计.md)

「智能体工具 → PPT生成智能体」支持多轮拟定、编辑和确认大纲。生成后可以点击幻灯片上的文字手动编辑，也可以在预览中继续发送修改要求。每次保存成稿都会记录一个版本，可从历史对话中回看、逐页预览或下载对应的 `.pptx`。PostgreSQL 按账号保存对话、大纲和版本内容，下载时根据所选版本生成文件。

### 配置 Qwen 对话与画像生成

在[阿里云百炼控制台](https://bailian.console.aliyun.com/)创建 API Key。在项目根目录的 `.env` 添加以下配置。已有 `.env` 时保留其他设置。

```dotenv
DASHSCOPE_API_KEY=你的百炼API密钥
DASHSCOPE_BASE_URL=https://dashscope.aliyuncs.com/compatible-mode/v1
DASHSCOPE_CHAT_MODEL=qwen-plus
DASHSCOPE_VISION_MODEL=qwen3-vl-plus
```

示例 URL 适用于北京地域的标准接口。其他地域或独立业务空间使用控制台所示的 Base URL。后端进程环境变量优先于 `.env`。保存后重启后端。开场问题、后续追问、选项和最终画像均通过配置的 Qwen API 生成。后端检查选项归属、JSON 结构及引用的用户原话。接口失败时页面保留当前输入，可以重试。[百炼 Key 官方说明](https://help.aliyun.com/zh/model-studio/get-api-key/) · [地域 Base URL](https://help.aliyun.com/zh/model-studio/base-url)

## 完整开发环境与数据服务

需要 Docker Desktop 的 Linux 引擎、Python 3.12 和 Node.js 24 LTS。从项目根目录执行以下命令。已有 `.env` 时保留本机配置。

```powershell
if (-not (Test-Path -LiteralPath '.env')) {
    Copy-Item -LiteralPath '.env.example' -Destination '.env'
    $localDbPassword = [Guid]::NewGuid().ToString('N')
    (Get-Content -LiteralPath '.env' -Raw).Replace('replace_with_local_password', $localDbPassword) |
        Set-Content -LiteralPath '.env' -Encoding ascii
}

docker compose up -d --wait
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend/requirements.lock.txt
.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini upgrade head
```

PostgreSQL 和 Redis 使用 `eduploit_postgres_data` 和 `eduploit_redis_data` 两个命名卷，由 Docker Desktop 的 Linux 数据盘保存。当前开发机的数据盘为 `D:\DockerData\DockerDesktopWSL\disk\DockerDesktopWSL\disk\docker_data.vhdx`。在其他机器上，卷随该机器的 Docker 数据盘位置保存。

Alembic 会依次启用 `vector`、创建账户与建档表、资料与作答表、生成事件与学习计划表。可用 `docker compose ps` 查看健康状态，并用 `.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini current` 查看数据库所在版本。[数据库设计](docs/数据库与权限设计.md)

在项目根目录运行后端测试。启用 PostgreSQL 集成测试时，会为每项测试创建并清理独立的 schema。

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location) 'backend')
$env:EDUPLOIT_TEST_POSTGRES = '1'
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests
```

启动后端。

```powershell
.\.venv\Scripts\python.exe -m uvicorn app.main:app --app-dir backend --reload --host 127.0.0.1
```

在另一终端启动前端。使用本项目的便携 Node.js 时，先将其目录加入当前终端的 PATH。

```powershell
if (Test-Path -LiteralPath '.tools/node-path.txt') {
    $projectNodePath = (Get-Content -LiteralPath '.tools/node-path.txt' -Raw).Trim()
    $env:Path = "$projectNodePath;$env:Path"
}
node --version
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run dev
```

打开 [前端](http://127.0.0.1:5173) 或 [FastAPI 文档](http://127.0.0.1:8000/docs)。[就绪检查](http://127.0.0.1:8000/api/health/ready) 同时验证 pgvector 查询和 Redis 连接。运行 `npm.cmd --prefix frontend run build` 检查类型与构建。

## Qwen API

后端读取进程环境变量或本机 `.env` 中的 `DASHSCOPE_API_KEY`。模型名、地域 Base URL 和向量维度见 `.env.example`。普通健康检查可在未配置模型 Key 时运行。

可单独运行模型检查。它向百炼发送一条简短的测试对话和一条测试文本，验证结构化输出与向量维度。

```powershell
Push-Location backend
try {
    ..\.venv\Scripts\python.exe -m app.check_model_api
} finally {
    Pop-Location
}
```

Docker 数据服务可用 `docker compose stop` 暂停。再次启动时会继续使用已存在的数据卷。
