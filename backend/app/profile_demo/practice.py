from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import database
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.activity import course_key
from app.profile_demo.assessment import Assessment, PlanStep, ScoredEvidence, evaluate
from app.profile_demo.chat_profile import sync_chat_profile


router = APIRouter(prefix="/practice", tags=["learning-practice"])
SignedInAccount = Annotated[Account, Depends(require_account)]
RUBRIC_VERSION = "practice-v1"
PracticeAxis = Literal["concept_understanding", "problem_solving", "transfer", "retention"]


@dataclass(frozen=True)
class Item:
    skill: str
    prompt: str
    options: tuple[str, ...]
    correct: int
    explanation: str
    axis: PracticeAxis = "concept_understanding"
    points: tuple[int, ...] = ()
    errors: tuple[str | None, ...] = ()


ITEMS = {
    "ds-bfs": Item("数据结构·图遍历", "广度优先搜索（BFS）通常使用哪种容器保存待访问顶点？",
                     ("栈", "队列", "最小堆"), 1, "队列先进先出，保证较早进入的顶点按层处理。"),
    "ds-dfs": Item("数据结构·图遍历", "深度优先搜索（DFS）的递归过程最接近哪种数据结构？",
                     ("队列", "散列表", "栈"), 2, "递归调用按后进先出返回，调用栈保存当前路径。"),
    "ds-stack": Item("数据结构·栈与队列", "向空栈依次压入 A、B，再弹出一次，得到什么？",
                       ("B", "A", "空"), 0, "栈后进先出，所以最后压入的 B 首先弹出。"),
    "ds-queue": Item("数据结构·栈与队列", "向空队列依次放入 A、B，再出队一次，得到什么？",
                       ("B", "A", "空"), 1, "队列先进先出，所以最早进入的 A 首先出队。",
                       errors=("把最近入队的元素先取出", None, None)),
    "ds-route": Item("数据结构·图遍历", "无权图中要找最少边数的路线。哪套思路完整？",
                     ("按边数一层层 BFS，第一次到达目标时回溯父节点", "使用 BFS，找到目标后按访问顺序输出节点",
                      "用 DFS 找到任意一条路即结束"), 0, "按层探索保证最少边数，父节点用于回溯实际路径。",
                     "problem_solving", (6, 4, 2)),
    "ds-brackets": Item("数据结构·栈与队列", "括号可以嵌套并有多种类型。哪套匹配步骤完整？",
                        ("给左右括号分别计数", "遇到右括号时弹出最近的左括号，但忽略类型",
                         "左括号入栈，右括号检查栈顶类型并弹出，结束时检查空栈"), 2,
                        "最近未配对的左括号必须和当前右括号类型匹配，最终空栈才代表全部配对。",
                        "problem_solving", (0, 4, 6)),
    "ds-ring-reason": Item("数据结构·栈与队列", "容量 N 的循环队列预留一个空位。如何区分空和满并完成入队？",
                           ("头尾相等表示空；尾的下一位置等于头表示满；未满先写尾位置再移动尾",
                            "头尾相等表示满；任何情况下都移动尾再写入",
                            "用取模计算尾的下一位置，但直接覆盖该位置而不检查头"), 0,
                           "预留位可区分空与满，入队先写当前尾位置，再按取模规则前进。",
                           "problem_solving", (6, 0, 2)),
    "ds-weighted-variant": Item("数据结构·图遍历", "给 BFS 寻路题增加不同的非负边权，怎样求总成本最小的路线？",
                               ("仍按边数 BFS，第一次到达即返回", "用最小优先队列按已知成本扩展，松弛边并记录父节点",
                                "用优先队列，但只记录经过的边数"), 1,
                               "Dijkstra 依据累计边权扩展，还可沿父节点回溯并核对路径的总成本。",
                               "transfer", (0, 6, 2)),
    "ds-urgent-variant": Item("数据结构·栈与队列", "打印任务原本先到先服务。现在紧急任务优先，同等级仍按到达顺序。怎么改？",
                             ("维护高、低两个 FIFO 队列，优先取高队列；用交错到达的两类任务验证",
                              "紧急任务统一压到原队列头，连续紧急任务也如此", "把所有任务改成栈，仅验证普通任务"), 0,
                             "分队列实现等级优先并保留同级 FIFO。连续紧急任务直接插队会颠倒它们自己的顺序。",
                             "transfer", (6, 2, 0)),
    "ds-review-levels": Item("数据结构·图遍历", "BFS 已加入起点 S。S 相邻 A、B，A 连到 C。探索时会在 B 之前弹出 C 吗？",
                             ("会，处理完 A 就立刻处理 C", "不会，B 先进入队列", "有环时一定会"), 1,
                             "B 先入队，C 在处理 A 时才入队，因此先处理 B。", "retention"),
    "ds-review-queue": Item("数据结构·栈与队列", "空队列依次入队 3、7，出队一次，再入队 9。下次出队得到什么？",
                            ("9", "3", "7"), 2, "第一次出队移除了 3，随后 9 排在 7 后面。", "retention",
                            errors=("把最近入队的元素先取出", None, None)),
}


class PracticeItem(BaseModel):
    id: str
    prompt: str
    options: tuple[str, ...]
    selected: int | None
    correct: int | None
    explanation: str | None
    score: int | None = None
    maximum: int | None = None


class SubmittedAnswer(BaseModel):
    option: int = Field(strict=True, ge=0)


def item_view(item_id: str, item: Item, selected: int | None) -> PracticeItem:
    return PracticeItem(
        id=item_id, prompt=item.prompt, options=item.options, selected=selected,
        correct=item.correct if selected is not None else None,
        explanation=item.explanation if selected is not None else None,
        score=(item.points[selected] if item.points else int(selected == item.correct)) if selected is not None else None,
        maximum=max(item.points, default=1) if selected is not None else None,
    )


def review_anchor(connection: Connection, user_id: UUID, item: Item) -> datetime | None:
    anchor = connection.scalar(text("""
        SELECT min(evaluated_at) FROM learning_attempts
        WHERE user_id = :owner AND skill_key = :skill AND assessment_axis = 'concept_understanding'
          AND first_independent_attempt AND score = maximum_score
    """), {"owner": user_id, "skill": item.skill})
    if anchor is not None and timedelta(days=2) <= datetime.now(UTC) - anchor <= timedelta(days=14):
        return anchor
    return None


@router.get("/items")
def list_items(account: SignedInAccount, axis: PracticeAxis = "concept_understanding") -> list[PracticeItem]:
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT answer_payload ->> 'item_id' AS item_id, (answer_payload ->> 'option')::integer AS selected
            FROM learning_attempts WHERE user_id = :user_id AND task_id IS NULL AND rubric_version = :rubric
        """), {"user_id": account.id, "rubric": RUBRIC_VERSION})
        answers = {row.item_id: row.selected for row in rows}
        return [item_view(item_id, item, answers.get(item_id)) for item_id, item in ITEMS.items()
                if item.axis == axis and (axis != "retention" or item_id in answers
                                          or review_anchor(connection, account.id, item) is not None)]


@router.post("/items/{item_id}/answer")
def submit_answer(item_id: str, answer: SubmittedAnswer, account: SignedInAccount) -> PracticeItem:
    item = ITEMS.get(item_id)
    if item is None:
        raise HTTPException(404, "未找到这道练习。")
    if answer.option >= len(item.options):
        raise HTTPException(422, "请选择本题的有效选项。")

    request_id = uuid5(NAMESPACE_URL, f"eduploit:{RUBRIC_VERSION}:{item_id}")
    with database.get_engine().begin() as connection:
        params = {"user_id": account.id, "request_id": request_id}
        read_answer = text("""
            SELECT (answer_payload ->> 'option')::integer FROM learning_attempts
            WHERE user_id = :user_id AND request_id = :request_id AND task_id IS NULL
        """)
        existing = connection.scalar(read_answer, params)
        if existing is not None:
            return item_view(item_id, item, existing)
        anchor = None
        if item.axis == "retention":
            anchor = review_anchor(connection, account.id, item)
            if anchor is None:
                raise HTTPException(409, "这道复查题会在首次通过该知识点后 48 小时至 14 天内开放。")
        connection.execute(text("""
            INSERT INTO learning_attempts (
                user_id, request_id, answer_payload, score, maximum_score, skill_key,
                rubric_version, assessment_axis, first_independent_attempt, evaluated_at, first_passed_at, error_tags
            )
            VALUES (
                :user_id, :request_id, jsonb_build_object('item_id', CAST(:item AS text), 'option', CAST(:option AS integer)),
                :score, :maximum, :skill, :rubric, :axis, true, clock_timestamp(), :anchor,
                CASE WHEN CAST(:error_tag AS text) IS NULL THEN '[]'::jsonb ELSE jsonb_build_array(CAST(:error_tag AS text)) END
            )
            ON CONFLICT (user_id, request_id) WHERE task_id IS NULL DO NOTHING
        """), {
            **params, "item": item_id, "option": answer.option,
            "score": item.points[answer.option] if item.points else int(answer.option == item.correct),
            "maximum": max(item.points, default=1), "skill": item.skill, "rubric": RUBRIC_VERSION,
            "axis": item.axis, "anchor": anchor,
            "error_tag": item.errors[answer.option] if item.errors else None,
        })
        selected = connection.execute(read_answer, params).scalar_one()
        sync_chat_profile(connection, account.id)
    return item_view(item_id, item, selected)


def read_assessment(user_id: UUID, course: str | None = None) -> Assessment:
    now = datetime.now(UTC)
    with database.get_engine().connect() as connection:
        attempts = connection.execute(text("""
            SELECT id, assessment_axis, skill_key, evaluated_at, score, maximum_score,
                   first_independent_attempt, first_passed_at
            FROM learning_attempts WHERE user_id = :user_id AND assessment_axis IS NOT NULL
                AND evaluated_at BETWEEN :since AND :now
        """), {"user_id": user_id, "since": now - timedelta(days=30), "now": now})
        evidence = [
            ScoredEvidence(str(row.id), row.assessment_axis, row.skill_key, row.evaluated_at, row.score,
                           row.maximum_score, row.first_independent_attempt, row.first_passed_at)
            for row in attempts if course is None or course_key(row.skill_key.split("·", 1)[0]) == course
        ]
        steps = connection.execute(text("""
            SELECT s.id, s.due_at, s.completed_at, t.goal FROM learning_plan_steps s
            JOIN learning_tasks t ON t.id = s.task_id AND t.user_id = s.user_id
            WHERE s.user_id = :user_id AND s.confirmed_at IS NOT NULL AND s.due_at BETWEEN :since AND :now
        """), {"user_id": user_id, "since": now - timedelta(days=14), "now": now})
        plan = [PlanStep(str(row.id), row.due_at, row.completed_at) for row in steps
                if course is None or course_key(row.goal) == course]
        if course is None:
            checklist = connection.execute(text("""
                SELECT task_id, due_at, completed_at FROM checklist_assessment_steps
                WHERE user_id = :user_id AND due_at BETWEEN :since AND :now
            """), {"user_id": user_id, "since": now - timedelta(days=14), "now": now})
            plan.extend(PlanStep(str(row.task_id), row.due_at, row.completed_at) for row in checklist)
    return evaluate(evidence, plan, now)
