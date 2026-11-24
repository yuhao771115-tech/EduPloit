import asyncio
from typing import Annotated

from fastapi import HTTPException
from pydantic import Field

from app.presentation_agent.agent import BATCH_TIMEOUT_SECONDS, DECK_TIMEOUT_SECONDS, PARALLEL_BATCHES
from app.presentation_agent.models import (
    MAX_CONTENT_SLIDES,
    ChatText,
    EditableText,
    Message,
    Outline,
    PresentationDocument,
    TextChange,
    apply_text_changes,
    document_fields,
)
from app.profile_demo.models import Shape
from app.profile_demo.qwen import request_json


class RevisionPlan(Shape):
    message: ChatText
    pages: list[Annotated[int, Field(ge=1, le=MAX_CONTENT_SLIDES + 2)]] = Field(max_length=MAX_CONTENT_SLIDES + 2)
    outline: Outline | None


class RevisionEdits(Shape):
    changes: list[TextChange] = Field(max_length=21)


PLAN_PROMPT = """你是演示文稿编辑助手。学生已经有一份 PPT，页面从 1 开始，1 是封面，2 是目录，3 开始是正文。
依据用户最新指令识别应修改的页面。明确页码优先，只有用户提到“当前页”或“这页”才使用 current_page。
目录中的部分标题同时用于正文页页眉。重命名部分标题时选择第 2 页。
改写标题、正文、术语和风格属于文字修改：pages 给出受影响的页面，outline 为 null。全稿指令可选择所有相关页面。
只有明确要求增删或重排页面时，outline 才给出调整后的大纲，pages 为空。总页数须在 3–20 页，保持其他标题内容。
不需要修改时直接答复或简短询问，给空的 pages 和 null outline。message 用一句话说明处理范围，暂不声称已修改。
只返回符合格式的 JSON。"""

EDIT_PROMPT = """按用户的最新指令修改现有演示文稿。fields 中每一项包含原文、页码、长度上限和字段名。
只返回需要更改的字段。field 必须与 fields 中的 key 完全一致，value 是新的纯文字，不含换行或 Markdown。
保留用户没有要求修改的文字，不要输出未修改项。不改变页数、要点数量和顺序。补充示例可融入相应页已有要点。
不得捏造来源或数据。根据原稿采用适当的语言。只返回符合格式的 JSON。"""


async def revise_batch(
    document: PresentationDocument,
    context: dict,
    fields: list[EditableText],
    slots: asyncio.Semaphore,
) -> list[TextChange]:
    payload = {**context, "fields": [field.model_dump() for field in fields]}
    allowed = {field.key for field in fields}
    for _ in range(2):
        async with slots:
            response = await request_json(
                EDIT_PROMPT, payload, RevisionEdits, 2400, timeout_seconds=BATCH_TIMEOUT_SECONDS,
            )
        keys = [change.field for change in response.changes]
        if len(set(keys)) == len(keys) and set(keys) <= allowed:
            try:
                apply_text_changes(document, response.changes)
            except ValueError as error:
                payload["correction"] = str(error)
            else:
                return response.changes
        else:
            payload["correction"] = "只编辑 fields 中列出的字段，每个字段最多出现一次。"
    raise HTTPException(502, "修改结果不符合当前页面的文字要求，原稿已保留。")


async def revise_deck(
    document: PresentationDocument, message: str, history: list[Message], current_page: int | None,
) -> tuple[RevisionPlan, PresentationDocument]:
    fields = list(document_fields(document).values())
    context = {
        "message": message, "current_page": current_page, "outline": document.outline.model_dump(),
        "history": [item.model_dump() for item in history[-6:]],
    }
    try:
        async with asyncio.timeout(DECK_TIMEOUT_SECONDS):
            plan = await request_json(PLAN_PROMPT, {
                **context,
                "pages": [
                    {"page": page, "text": [field.value for field in fields if field.page == page]}
                    for page in range(1, len(document.points) + 3)
                ],
            }, RevisionPlan, 1800, timeout_seconds=BATCH_TIMEOUT_SECONDS)
            if plan.outline is not None or not plan.pages:
                return plan, document

            pages = sorted(set(plan.pages))
            if pages[-1] > len(document.points) + 2:
                raise HTTPException(422, "指定的页码超出当前 PPT 范围。")

            slots = asyncio.Semaphore(PARALLEL_BATCHES)
            try:
                async with asyncio.TaskGroup() as group:
                    tasks = [
                        group.create_task(revise_batch(
                            document, context,
                            [field for field in fields if field.page in pages[start:start + 3]], slots,
                        ))
                        for start in range(0, len(pages), 3)
                    ]
            except* HTTPException as errors:
                raise errors.exceptions[0] from None
            edits = [change for task in tasks for change in task.result()]
            return plan, apply_text_changes(document, edits)
    except TimeoutError as error:
        raise HTTPException(504, "PPT 修改超时，当前成稿已保留。") from error
