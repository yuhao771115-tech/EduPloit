"""Create and populate the curated learning resource catalog."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import ARRAY


revision = "0026_resource_recommendations"
down_revision = "0025_course_practice"
branch_labels = None
depends_on = None


DATA = "数据结构"
ARCH = "计算机组成原理"
NETWORK = "计算机网络"
OS = "操作系统"
DB = "数据库系统"

# Titles describe the linked lesson. For a playlist link, the duration is for its selected part.
RESOURCES = (
    ("tree-traversal-video", DATA, "video", "二叉树的四种遍历", "用具体的树对比前序、中序、后序和层序遍历。", "哔哩哔哩 · labuladong",
     "https://www.bilibili.com/video/BV1TGXCYuEHs/", "https://i2.hdslb.com/bfs/archive/36c192d278afc146e7a980a6013ddee145258dd9.jpg", 803, "基础",
     ["二叉树", "二叉树遍历", "前序", "中序", "后序", "层序", "递归"]),
    ("cpu-video", ARCH, "video", "CPU 组成与五级流水线", "从取指到写回，串起 ALU、寄存器和控制单元。", "哔哩哔哩 · coolcomm通信实验室",
     "https://www.bilibili.com/video/BV1HijM6BECz/", "https://i1.hdslb.com/bfs/archive/b5696ed9855fc04710694721a1752df61ee3bc7e.jpg", 458, "基础",
     ["CPU", "处理器", "指令周期", "流水线", "寄存器", "ALU"]),
    ("tcp-handshake-video", NETWORK, "video", "TCP 三次握手和四次挥手", "跟着时序理解 TCP 建立连接与关闭连接的过程。", "哔哩哔哩 · 技术蛋老师",
     "https://www.bilibili.com/video/BV18h41187Ep/", "https://i0.hdslb.com/bfs/archive/53df1642d56b323f0b20857d5f30ece9fe61b5f3.jpg", 539, "基础",
     ["TCP", "传输控制协议", "三次握手", "四次挥手", "连接建立", "连接释放", "连接管理"]),
    ("fcfs-video", OS, "video", "CPU 调度算法 · 先来先服务", "从进程到达顺序入手，学习 FCFS 的调度规则。", "哔哩哔哩 · 西安交通大学课程",
     "https://www.bilibili.com/video/BV1CJ411M7VL/?p=22", "https://i1.hdslb.com/bfs/archive/eea98fc327707c78dc5606a25eb56ce69d2c408a.jpg", 465, "基础",
     ["CPU 调度", "进程调度", "先来先服务", "FCFS", "周转时间", "等待时间"]),
    ("sql-select-video", DB, "video", "SQL 入门 · SELECT 与 FROM", "通过简短示例练习选择字段和指定数据表。", "哔哩哔哩 · 卡卡老师讲数据科学",
     "https://www.bilibili.com/video/BV1eutUzUE2p/", "https://i1.hdslb.com/bfs/archive/05d56795ce8be65a9262bd045c018eb75caa47d9.jpg", 211, "基础",
     ["SQL", "查询", "SELECT", "FROM", "关系模型"]),
    ("tree-traversal-reading", DATA, "reading", "二叉树的递归与遍历", "对照教材代码，比较递归访问与用队列实现的层序遍历。", "Open Data Structures · Pat Morin",
     "https://opendatastructures.org/ods-java/6_1_BinaryTree_Basic_Binary.html", None, 900, "应用",
     ["二叉树", "二叉树遍历", "递归", "层序", "队列"]),
    ("bst-demo", DATA, "interactive", "二叉搜索树交互演示", "亲自执行插入、搜索和删除，观察各步如何改变树的形状。", "VisuAlgo",
     "https://visualgo.net/zh/bst", None, 720, "应用", ["二叉树", "二叉搜索树", "BST", "AVL", "树的插入与删除"]),
    ("tree-exercises", DATA, "exercise", "二叉树章节习题", "完成二叉树递归、遍历及搜索树相关的英文习题。", "Open Data Structures · Pat Morin",
     "https://opendatastructures.org/ods-java/6_3_Discussion_Exercises.html", None, 1500, "应用",
     ["二叉树", "二叉树遍历", "前序", "中序", "后序", "二叉搜索树", "递归"]),
    ("pipeline-video", ARCH, "video", "指令流水线基本概念", "从组成原理课程的流水线分集学习分段执行方式和基本指标。", "哔哩哔哩 · 复旦发哥带学408",
     "https://www.bilibili.com/video/BV1yp7dzdEFV/?p=23", "https://i1.hdslb.com/bfs/archive/4078b0153c7bbbe030e787e81df045ac61c36dc1.jpg", 1568, "基础",
     ["指令流水线", "流水线", "指令周期", "吞吐率"]),
    ("pipeline-reading", ARCH, "reading", "指令流水线与冒险", "学习流水线的阶段划分、数据依赖和控制冒险。", "OpenALG · Suk Jin Lee",
     "https://alg.manifoldapp.org/read/computer-organization/section/4e3aaa0a-6539-4d2b-a515-16e7efd99fc3", None, 1500, "应用",
     ["指令流水线", "流水线", "流水线冒险", "数据相关", "控制冒险", "数据通路"]),
    ("reliable-transfer-video", NETWORK, "video", "TCP 可靠传输 · 停止等待", "从停止等待协议认识确认和重传的基本思路。", "哔哩哔哩 · 0701-SecLab",
     "https://www.bilibili.com/video/BV1jK4y1e7BE/?p=174", "https://i2.hdslb.com/bfs/archive/283efb72c4403489c3cd66e4792ac8f17f217805.png", 463, "基础",
     ["TCP", "可靠传输", "停止等待", "超时重传", "累计确认"]),
    ("tcp-reading", NETWORK, "reading", "TCP 协议教材章节", "按章节阅读连接建立、可靠传输、滑动窗口和超时重传。", "Computer Networking · UCLouvain",
     "https://beta.computer-networking.info/syllabus/default/protocols/tcp.html", None, 1800, "应用",
     ["TCP", "可靠传输", "滑动窗口", "三次握手", "流量控制", "超时重传", "累计确认"]),
    ("reliable-transfer-exercises", NETWORK, "exercise", "可靠传输练习", "用时序和链路条件练习确认、重传与窗口机制。", "Computer Networking · UCLouvain",
     "https://beta.computer-networking.info/syllabus/default/exercises/reliability.html", None, 1200, "应用",
     ["TCP", "可靠传输", "停止等待", "滑动窗口", "超时重传", "累计确认"]),
    ("scheduling-reading", OS, "reading", "调度算法基础", "比较先来先服务、最短作业优先与轮转调度，理解周转和响应时间。", "Operating Systems: Three Easy Pieces",
     "https://pages.cs.wisc.edu/~remzi/OSTEP/cpu-sched.pdf", None, 1200, "应用",
     ["CPU 调度", "进程调度", "FCFS", "SJF", "RR", "轮转", "周转时间", "响应时间"]),
    ("threads-reading", OS, "reading", "线程与并发基础", "从程序计数器、寄存器和共享地址空间理解线程。", "Operating Systems: Three Easy Pieces",
     "https://pages.cs.wisc.edu/~remzi/OSTEP/threads-intro.pdf", None, 900, "基础",
     ["进程", "线程", "并发", "竞争条件", "上下文切换"]),
    ("sql-joins-video", DB, "video", "SQL 表连接示例", "对比内连接与外连接，观察匹配条件如何改变查询结果。", "哔哩哔哩 · 沃趣 Squids 数据库平台",
     "https://www.bilibili.com/video/BV1Cj411o7e4/", "https://i1.hdslb.com/bfs/archive/09587ff751648994a1d81daec39e9e4b16b3f311.jpg", 1299, "应用",
     ["SQL", "JOIN", "表连接", "内连接", "外连接", "查询"]),
    ("sql-joins-reading", DB, "reading", "PostgreSQL 17 表连接教程", "通过查询示例理解内连接、左外连接以及表别名。", "PostgreSQL 17 官方文档",
     "https://www.postgresql.org/docs/17/tutorial-join.html", None, 720, "应用",
     ["SQL", "JOIN", "表连接", "内连接", "外连接", "查询"]),
    ("normalization-reading", DB, "reading", "数据库规范化", "通过关系模式分解理解函数依赖与第一至第三范式。", "BCcampus · Database Design",
     "https://opentextbc.ca/dbdesign01/chapter/chapter-12-normalization/", None, 1200, "应用",
     ["规范化", "函数依赖", "范式", "第一范式", "第二范式", "第三范式", "关系模型"]),
    ("sql-lab", DB, "exercise", "SQL 查询与数据操作实验", "按实验题练习建表、查询、修改和索引，可逐项对照参考答案。", "BCcampus · Database Design",
     "https://opentextbc.ca/dbdesign01/back-matter/appendix-d-sql-lab-with-solution/", None, 1500, "应用",
     ["SQL", "SELECT", "JOIN", "查询", "数据操作", "索引"]),
)


def upgrade() -> None:
    catalog = op.create_table(
        "recommended_learning_resources",
        sa.Column("slug", sa.Text(), primary_key=True),
        sa.Column("course", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("provider", sa.Text(), nullable=False),
        sa.Column("url", sa.Text(), nullable=False, unique=True),
        sa.Column("cover_url", sa.Text()),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.Column("level", sa.Text(), nullable=False),
        sa.Column("topics", ARRAY(sa.Text()), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.CheckConstraint("kind IN ('video', 'reading', 'interactive', 'exercise')", name="ck_recommended_resource_kind"),
        sa.CheckConstraint("duration_seconds > 0 AND cardinality(topics) > 0", name="ck_recommended_resource_content"),
        sa.CheckConstraint("kind <> 'video' OR cover_url IS NOT NULL", name="ck_recommended_video_cover"),
    )
    columns = ["slug", "course", "kind", "title", "description", "provider", "url", "cover_url", "duration_seconds", "level", "topics"]
    op.bulk_insert(catalog, [
        dict(zip(columns, resource, strict=True), position=position)
        for position, resource in enumerate(RESOURCES)
    ])


def downgrade() -> None:
    op.drop_table("recommended_learning_resources")
