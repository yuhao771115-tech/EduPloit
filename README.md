# EduPloit

面向课程学习、算法竞赛和文献阅读的个性化学习系统，提供学习画像、课程资源生成、练习与智能体工具。 [技术栈与部署架构](docs/技术栈与部署架构.md) · [开发计划](docs/开发计划.md)

## 下载与启动

首次使用请按 [Windows 零基础启动指南](docs/启动程序.md) 安装 Docker Desktop、创建并连接数据库、配置阿里云百炼 API Key，然后安装 Python 3.12 和 Node.js 24 LTS，启动前后端。

## 功能入口

在登录页注册并完成画像问答后，进入「个人信息」查看知识基础、六维学习状态和近期学习目标。在「多模态资源学习」用自然语言说明想学的课程或知识点，课程智能体自动安排图文讲义、知识图谱、讲解视频、训练题单和拓展阅读。题单复用同一学习目标，有合适的题库时从中选题，其余主题由模型出题并复核。题单可从对话里的资源卡打开作答。账号、画像、作答和学习对话由 PostgreSQL 保存。 [启动后的登录页](http://127.0.0.1:5173/) · [个人画像页面设计](docs/个人画像页面设计.md)

拓展阅读依据本轮目标、画像与可用时长，从已发布的课程知识库安排阅读顺序和阅读重点。卡片中的原文链接指向已入库的小节。新环境可在升级数据库后，将 `PYTHONPATH` 设为 `backend`，在项目根目录用虚拟环境依次执行 `python -m app.seed_course_knowledge download` 和 `python -m app.seed_course_knowledge import`。两条命令都可加 `--course data-structures` 来处理《数据结构》资料。知识库缺少匹配原文时，阅读卡会提示资料覆盖情况。

在「智能体工具 → 课程辅导智能体」可上传 PNG、JPG、WebP、PDF、DOCX 和 PPTX 资料。输入主题或添加资料后，点「生成图文讲义」。成品含示意图、例题推演、对照和自测，可从对话历史再次打开。

在「智能体工具 → 知识图谱智能体」输入想梳理的主题或学习目标后，生成对应的知识图谱。可先点击「润色」补充学习范围、知识层级和希望看到的关系，再编辑或撤销。点击圆形节点可查看定义、要点、示例和相关知识，并进入课程辅导生成讲义。点击「历史记录」可以重新打开自己生成过的图谱。

「智能体工具 → PPT生成智能体」支持多轮拟定、编辑和确认大纲。生成后可以点击幻灯片上的文字手动编辑，也可以在预览中继续发送修改要求。每次保存成稿都会记录一个版本，可从历史对话中回看、逐页预览或下载对应的 `.pptx`。PostgreSQL 按账号保存对话、大纲和版本内容，下载时根据所选版本生成文件。

「智能体工具」里的图片和视频生成页支持选择画面比例、查看任务进度、预览和下载作品。视频支持 5 秒和 10 秒。多模态资源学习、课程辅导、PPT、图片和视频输入框右下角的「润色」可整理草稿，用户可以继续编辑或撤销后再提交。

「智能体工具 → 算法练习智能体」提供 Python 和 C/C++ 两条路线，各有 7 道选择题和 3 道代码补全题。测评完成后，从 PostgreSQL 中的 100 道训练题推荐 10 道。题干和测试用例适配站内判题，每道训练题保留原题或参考链接。C/C++ 使用两种语言共有的整数、数组和控制流语法，通过受限解释器判题，无需安装编译器。题库随 Alembic 迁移导入。[CSES 题库](https://cses.fi/problemset/) · [LeetCode 经典面试 150 题](https://leetcode.com/studyplan/top-interview-150/)

「智能体工具 → 课程题目训练智能体」支持《数据结构》整科诊断、章节专项和《计算机网络》的 TCP 专题，也可以在「多模态资源学习」中发起。简答题支持输入文字或上传手写答案图片。核对识别内容后提交，可查看逐项得分、反馈和参考答案。符合条件的客观题独立作答进入课程画像与六维评鉴，下一轮可根据提交结果安排专项复习。 [课程题目训练智能体设计](docs/课程题目训练智能体设计.md)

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

## 开发验证

在项目根目录运行后端测试。启用 PostgreSQL 集成测试时，会为每项测试创建并清理独立的 schema。

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location) 'backend')
$env:EDUPLOIT_TEST_POSTGRES = '1'
.\.venv\Scripts\python.exe -m unittest discover -s backend/tests
```

运行 `npm.cmd --prefix frontend run build` 检查前端类型与构建。数据库当前版本可通过 `.\.venv\Scripts\python.exe -m alembic -c backend/alembic.ini current` 查看。 [数据库设计](docs/数据库与权限设计.md)

### PPT 模板库

导入模板是可选步骤。导入脚本读取五份带封面配图的 EduPloit 原版文件，文件名按 `EduPloit-简约风PPT模板.pptx` 的格式命名，另外四份分别使用科技风、商务风、创意风和国风。已取得这五份文件的用户，可在数据库迁移后从项目根目录运行以下命令，将路径换成实际素材目录。

```powershell
$env:PYTHONPATH = 'backend'
.\.venv\Scripts\python.exe -m app.presentation_agent.seed_templates 'C:/EduPloitTemplates'
```

导入会生成风格向量，将风格描述、排版规则和模板版本写入 PostgreSQL，并保存原始 PPTX 和封面配图。默认素材目录为项目下的 `.tools/presentation-template-library`，可通过 `PRESENTATION_TEMPLATE_DIR` 设置实际存储目录。迁移或备份时应同时保留数据库和该素材目录。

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
