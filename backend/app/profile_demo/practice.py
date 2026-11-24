from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field

from app.profile_demo.accounts import Account, require_account
from app.profile_demo.assessment import ScoredEvidence


router = APIRouter(prefix="/practice", tags=["learning-practice"])
SignedInAccount = Annotated[Account, Depends(require_account)]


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
async def list_items(account: SignedInAccount) -> list[PracticeItem]:
    return [item_view(item_id, item, account.practice_answers.get(item_id)) for item_id, item in ITEMS.items()]


@router.post("/items/{item_id}/answer")
async def submit_answer(item_id: str, answer: SubmittedAnswer, account: SignedInAccount) -> PracticeItem:
    item = ITEMS.get(item_id)
    if item is None:
        raise HTTPException(404, "未找到这道练习。")
    if answer.option >= len(item.options):
        raise HTTPException(422, "请选择本题的有效选项。")

    if item_id not in account.practice_answers:
        account.practice_answers[item_id] = answer.option
        account.evidence.append(ScoredEvidence(
            source_id=f"practice-v1:{item_id}", axis="concept_understanding", skill=item.skill,
            evaluated_at=datetime.now(UTC), earned=float(answer.option == item.correct), maximum=1,
            first_independent_attempt=True,
        ))
    return item_view(item_id, item, account.practice_answers[item_id])
