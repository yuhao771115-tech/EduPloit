from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated
from uuid import NAMESPACE_URL, UUID, uuid5

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import text

from app import database
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.assessment import Assessment, PlanStep, ScoredEvidence, evaluate


router = APIRouter(prefix="/practice", tags=["learning-practice"])
SignedInAccount = Annotated[Account, Depends(require_account)]
RUBRIC_VERSION = "practice-v1"


@dataclass(frozen=True)
class Item:
    skill: str
    prompt: str
    options: tuple[str, ...]
    correct: int
    explanation: str


ITEMS = {
    "ds-bfs": Item("数据结构·图遍历", "广度优先搜索（BFS）通常使用哪种容器保存待访问顶点？",
                     ("栈", "队列", "最小堆"), 1, "队列先进先出，保证较早进入的顶点按层处理。"),
    "ds-dfs": Item("数据结构·图遍历", "深度优先搜索（DFS）的递归过程最接近哪种数据结构？",
                     ("队列", "散列表", "栈"), 2, "递归调用按后进先出返回，调用栈保存当前路径。"),
    "ds-stack": Item("数据结构·栈与队列", "向空栈依次压入 A、B，再弹出一次，得到什么？",
                       ("B", "A", "空"), 0, "栈后进先出，所以最后压入的 B 首先弹出。"),
    "ds-queue": Item("数据结构·栈与队列", "向空队列依次放入 A、B，再出队一次，得到什么？",
                       ("B", "A", "空"), 1, "队列先进先出，所以最早进入的 A 首先出队。"),
}


class PracticeItem(BaseModel):
    id: str
    prompt: str
    options: tuple[str, ...]
    selected: int | None
    correct: int | None
    explanation: str | None


class SubmittedAnswer(BaseModel):
    option: int = Field(strict=True, ge=0)


def item_view(item_id: str, item: Item, selected: int | None) -> PracticeItem:
    return PracticeItem(
        id=item_id, prompt=item.prompt, options=item.options, selected=selected,
        correct=item.correct if selected is not None else None,
        explanation=item.explanation if selected is not None else None,
    )


@router.get("/items")
def list_items(account: SignedInAccount) -> list[PracticeItem]:
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT answer_payload ->> 'item_id' AS item_id, (answer_payload ->> 'option')::integer AS selected
            FROM learning_attempts WHERE user_id = :user_id AND task_id IS NULL AND rubric_version = :rubric
        """), {"user_id": account.id, "rubric": RUBRIC_VERSION})
        answers = {row.item_id: row.selected for row in rows}
    return [item_view(item_id, item, answers.get(item_id)) for item_id, item in ITEMS.items()]


@router.post("/items/{item_id}/answer")
def submit_answer(item_id: str, answer: SubmittedAnswer, account: SignedInAccount) -> PracticeItem:
    item = ITEMS.get(item_id)
    if item is None:
        raise HTTPException(404, "未找到这道练习。")
    if answer.option >= len(item.options):
        raise HTTPException(422, "请选择本题的有效选项。")

    request_id = uuid5(NAMESPACE_URL, f"eduploit:{RUBRIC_VERSION}:{item_id}")
    with database.get_engine().begin() as connection:
        connection.execute(text("""
            INSERT INTO learning_attempts (
                user_id, request_id, answer_payload, score, maximum_score, skill_key,
                rubric_version, assessment_axis, first_independent_attempt, evaluated_at
            )
            VALUES (
                :user_id, :request_id, jsonb_build_object('item_id', CAST(:item AS text), 'option', CAST(:option AS integer)),
                :score, 1, :skill, :rubric, 'concept_understanding', true, now()
            )
            ON CONFLICT (user_id, request_id) WHERE task_id IS NULL DO NOTHING
        """), {
            "user_id": account.id, "request_id": request_id, "item": item_id, "option": answer.option,
            "score": int(answer.option == item.correct), "skill": item.skill, "rubric": RUBRIC_VERSION,
        })
        selected = connection.execute(text("""
            SELECT (answer_payload ->> 'option')::integer
            FROM learning_attempts WHERE user_id = :user_id AND request_id = :request_id AND task_id IS NULL
        """), {"user_id": account.id, "request_id": request_id}).scalar_one()
    return item_view(item_id, item, selected)


def read_assessment(user_id: UUID) -> Assessment:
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
            for row in attempts
        ]
        steps = connection.execute(text("""
            SELECT id, due_at, completed_at FROM learning_plan_steps
            WHERE user_id = :user_id AND confirmed_at IS NOT NULL AND due_at BETWEEN :since AND :now
        """), {"user_id": user_id, "since": now - timedelta(days=14), "now": now})
        plan = [PlanStep(str(row.id), row.due_at, row.completed_at) for row in steps]
    return evaluate(evidence, plan, now)
