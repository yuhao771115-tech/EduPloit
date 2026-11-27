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

在课程辅导页输入主题或添加课程资料后，点「生成图文讲义」。成品含示意图、例题推演、对照和自测，可从对话历史再次打开。

在「智能体工具 → 知识图谱智能体」输入想梳理的主题或学习目标后，生成对应的知识图谱。可先点击「润色」补充学习范围、知识层级和希望看到的关系，再编辑或撤销。点击圆形节点可查看定义、要点、示例和相关知识，并进入课程辅导生成讲义。点击「历史记录」可以重新打开自己生成过的图谱。

「智能体工具 → PPT生成智能体」支持多轮拟定、编辑和确认大纲。生成后可以点击幻灯片上的文字手动编辑，也可以在预览中继续发送修改要求。每次保存成稿都会记录一个版本，可从历史对话中回看、逐页预览或下载对应的 `.pptx`。PostgreSQL 按账号保存对话、大纲和版本内容，下载时根据所选版本生成文件。

「智能体工具」里的图片和视频生成页支持选择画面比例、查看任务进度、预览和下载作品。视频支持 5 秒和 10 秒。课程学习、课程辅导、PPT、图片和视频输入框右下角的「润色」可整理草稿，用户可以继续编辑或撤销后再提交。

「智能体工具 → 算法练习智能体」提供 Python 和 C/C++ 两条路线，各有 7 道选择题和 3 道代码补全题。测评完成后，从 PostgreSQL 中的 100 道训练题推荐 10 道。题干和测试用例适配站内判题，每道训练题保留原题或参考链接。C/C++ 使用两种语言共有的整数、数组和控制流语法，通过受限解释器判题，无需安装编译器。题库随 Alembic 迁移导入。[CSES 题库](https://cses.fi/problemset/) · [LeetCode 经典面试 150 题](https://leetcode.com/studyplan/top-interview-150/)

「智能体工具 → 英语练习智能体」支持文字对话、麦克风录音、音频上传和手写英文图片识别。每次录音最长 60 秒，上传支持 WAV、MP3、WebM、OGG、Opus、FLAC 音频和 PNG、JPG、WebP 图片。麦克风需在 localhost 或 HTTPS 页面授权。识别文本随聊天存入 PostgreSQL，原始录音和图片仅用于当次识别。语音通过 `DASHSCOPE_ASR_MODEL` 配置，默认 `qwen3-asr-flash`。手写文字通过 `DASHSCOPE_OCR_MODEL` 配置，默认 `qwen3.5-ocr`。[语音识别文档](https://help.aliyun.com/zh/model-studio/recording-file-recognition-qwen) · [文字识别文档](https://www.alibabacloud.com/help/en/model-studio/qwen-vl-ocr)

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

### PPT 模板库

数据库升级到 Alembic 最新版本后，将五份 EduPloit 原版 PPTX 放在同一目录。采用默认的样例目录时，从项目根目录运行导入命令。

```powershell
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -m app.presentation_agent.seed_templates .tools/ppt-style-samples/files
```

导入会生成五条风格向量，将风格描述、排版规则和模板版本写入 PostgreSQL，并保存原始 PPTX 和封面配图。默认素材目录为项目下的 `.tools/presentation-template-library`，可通过 `PRESENTATION_TEMPLATE_DIR` 指定 E 盘目录。迁移或备份时应同时保留数据库和该素材目录。

大纲会显示风格选项和智能体根据对话推荐的模板。选中一种风格后，再确认大纲并生成 PPT。成稿预览中的风格选择会保存为新的版本。图表采用学生提供的数值，例如在对话中发送「第 3 页图表：第 1 周=12，第 2 周=18，第 3 周=24」。下载后的图表可在 PowerPoint 中编辑数据。

## Qwen API

后端读取进程环境变量或本机 `.env` 中的 `DASHSCOPE_API_KEY`。模型名、地域 Base URL 和向量维度见 `.env.example`。普通健康检查可在未配置模型 Key 时运行。

图像和视频使用同一密钥调用万相 2.6 异步接口。媒体 API 默认沿用聊天 API 所在的地域域名，独立业务空间可设置 `DASHSCOPE_MEDIA_BASE_URL`。PostgreSQL 保留任务状态和历史，完成的 PNG 与 MP4 默认保存在项目的 `.tools/generated-media`，可通过 `MEDIA_STORAGE_DIR` 指定存储目录。[文生图接口](https://help.aliyun.com/zh/model-studio/text-to-image-v2-api-reference) · [文生视频接口](https://help.aliyun.com/zh/model-studio/legacy-wan-text-to-video-api-reference)

### 知识点讲解视频

进入「智能体工具 → 知识点讲解视频智能体」，输入知识点和卡住的问题，选择男助教晨煦或女助教芊悦并生成微课。Qwen 编写分镜，百炼语音模型按句配音，FFmpeg 合成角色、字幕和步骤画面。支持概念要点、流程步骤及代码高亮。BFS 示例额外使用程序计算无权图遍历和队列变化。

运行前升级数据库迁移，并确保服务器可以从 PATH 找到带 `libx264` 编码器的 FFmpeg，以及可用的中文字体。可通过 `LESSON_VIDEO_FFMPEG` 和 `LESSON_VIDEO_FONT` 指定路径。成片默认保存在 `.tools/lesson-videos`，可用 `LESSON_VIDEO_DIR` 指定其他目录。讲解分镜、状态和历史按账号保存在 PostgreSQL。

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
