"""Install the curated public interview question bank."""

from alembic import op
import sqlalchemy as sa

revision = "0033_interview_practice"
down_revision = "0032_designed_resumes"
branch_labels = None
depends_on = None

QUESTIONS = (
    ("bytedance", "后端开发", 2020, "reported", "计算机网络", "TCP 建立和释放连接分别经过哪些步骤？TIME_WAIT 期间再次收到对端的 FIN 时应怎样处理？", "按建立和关闭两个阶段解释状态变化，说明重发 ACK 和等待 2MSL 的意义。", "https://www.nowcoder.com/discuss/353157333268242432"),
    ("bytedance", "后端开发", 2020, "reported", "算法", "给定整数序列，如何求最长严格上升子序列的长度？说明状态定义与时间复杂度。", "先定义以某位置结尾的最优长度，再讨论如何用二分维护候选尾值。", "https://www.nowcoder.com/discuss/353157333268242432"),
    ("bytedance", "后端开发", 2025, "reported", "数据库", "MySQL 有联合索引 (a, b, c)。比较仅按 (a, b)、(a, c) 和 (b, c) 等值筛选时，能利用哪些索引列？", "从最左前缀说明连续列与跳列的区别，区分索引定位和过滤，并说明应通过执行计划验证。", "https://www.nowcoder.com/discuss/922828057570709504"),
    ("microsoft", "SDE 2", 2024, "reported", "系统设计", "设计支持读取和写入的 LRU 缓存，并在容量达到上限后淘汰数据。怎样测试访问后顺序更新？", "考虑哈希表与双向链表、更新已有键、容量边界和操作复杂度。", "https://leetcode.com/discuss/post/5609448/"),
    ("microsoft", "SDE 2", 2024, "reported", "算法", "如何求字符串中最长的不重复连续子串的长度？用一个有重复字符的例子解释指针变化。", "用滑动窗口记录字符位置，避免窗口左端回退，再说明线性复杂度。", "https://leetcode.com/discuss/post/5609448/"),
    ("amazon", "SDE 1", 2024, "reported", "算法", "给定课程及先修关系，输出一种可以完成所有课程的修读顺序；无解时说明原因。", "将先修关系建成有向图，维护入度，用处理过的节点数量判断是否有环。", "https://leetcode.com/discuss/post/6369243/"),
    ("amazon", "SDE 1", 2024, "reported", "行为面试", "举例说明你如何主动承担原职责以外的工作，并用实际结果说明这次行动的价值。", "用情境、任务、行动、结果组织回答，讲清个人行动和可核实的结果。", "https://leetcode.com/discuss/post/6369243/"),
    ("amazon", "软件开发", None, "official", "行为面试", "说说你遇到一个有多种解决办法的问题时，如何比较方案并做出选择，最后结果如何？", "明确决策标准、取舍、个人责任和结果。", "https://s3.amazonaws.com/prod-users-asset/email-uploads/acaa3775-2d0e-4e7d-a893-113e39602a6f/Application%20Handbook%2C%20Job%20description%2C%20Amazon%20Brochure_compressed.pdf#page=13"),
    ("google", "Software Engineer L4", 2025, "reported", "算法", "将租车预约表示为起止时间，合并重叠预约并输出互不重叠的时间段。说明相邻时间段如何处理。", "先按开始时间排序，再扫描更新当前段的结束时间。明确端点约定并讨论复杂度。", "https://leetcode.com/discuss/post/6775581/"),
)


def upgrade() -> None:
    bank = op.create_table(
        "interview_practice_questions",
        sa.Column("id", sa.Integer(), primary_key=True, autoincrement=False),
        sa.Column("company", sa.String(40), nullable=False),
        sa.Column("role", sa.String(100), nullable=False),
        sa.Column("year", sa.SmallInteger()),
        sa.Column("source_kind", sa.String(12), nullable=False),
        sa.Column("category", sa.String(24), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("guide", sa.Text(), nullable=False),
        sa.Column("source_url", sa.Text(), nullable=False),
        sa.CheckConstraint("source_kind IN ('reported', 'official')"),
    )
    op.create_index("ix_interview_practice_company", bank.name, ["company"])
    fields = ("company", "role", "year", "source_kind", "category", "question", "guide", "source_url")
    op.bulk_insert(bank, [{"id": index, **dict(zip(fields, question, strict=True))}
                          for index, question in enumerate(QUESTIONS, 1)])


def downgrade() -> None:
    op.drop_table("interview_practice_questions")
