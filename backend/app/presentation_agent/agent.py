import asyncio
from collections import defaultdict, deque
import logging
import re

from fastapi import HTTPException

from app.presentation_agent.chart_input import charts_from_history
from app.presentation_agent.models import (
    MAX_CONTENT_SLIDES,
    PAGES_PER_BATCH,
    DeckCopy,
    GenerationRequest,
    Message,
    OutlineReply,
    OutlineRequest,
    PresentationDocument,
)
from app.profile_demo.qwen import request_json


logger = logging.getLogger(__name__)
PARALLEL_BATCHES = 3
BATCH_TIMEOUT_SECONDS = 45
DECK_TIMEOUT_SECONDS = 110

OUTLINE_PROMPT = """你是 EduPloit 的演示文稿策划助手。根据用户的最新需求、对话和当前大纲，返回简短回复和结构化大纲。
用户给出了可用主题时直接给出大纲。主题完全不明时用一句简短问题确认，并将 outline 设为 null。
大纲的 title 是演示文稿名称，subtitle 可写面向的听众或场合，也可留空。sections 的 title 依次构成目录和各部分的大标题。
每个部分的 topics 是一组正文页的小标题。小标题应说明该页讲什么，避免同义重复和宽泛套话。
总页数为封面一页、目录一页和每个小标题一页。尽量满足用户给出的总页数，允许 3–20 页。
输入包含 required_content_pages 时，所有 sections 的 topics 数量之和必须严格等于这个值。
chart_pages 是用户提供图表数据的成稿页码，封面是第 1 页。对这些正文页安排与数据主题相符的小标题。回复描述大纲即可，不要声称已生成或嵌入图表。
各部分至少一个小标题，最多六个部分，所有小标题合计最多十八个。用户只要求修改一部分时保留其余大纲。
用户只问大纲相关问题时可以仅答复并将 outline 设为 null。当前大纲是学生可能亲自编辑过的最新版本。
保持用户指定的语言和术语。只返回符合格式的 JSON。"""

COPY_PROMPT = """你是 EduPloit 的演示文稿撰稿助手。输入包含学生确认的大纲、对话需求和本批需要撰写的页。
为 requested_pages 中每个 page 生成 2–4 条可直接展示的要点，通常每条 30–50 字，最多 100 字。
outline 用于了解全稿结构。只生成 requested_pages 中的页，保留其中的全稿页号，避免重复讲解其他页的小标题。
不在 points 重复小标题或目录。不要更换页号，不要增删页。优先使用用户给出的事实与材料，避免捏造数据和来源。
涉及项目实施、测试结果、性能、准确率、用户反馈时，只有用户明确提供的事实和数值才可作为已完成的结果。
缺少实际数据时，描述待验证的指标、测试方法或目标。不要补写通过率、数量、日期、缺陷记录、部署情况或评审结论。
如果主题适合示例或步骤，可给清楚且可验证的示例。结论有适用条件时，把关键条件写清楚。遵循已确认大纲的语言。只返回符合格式的 JSON。"""

TOTAL_PAGES = re.compile(r"(?:总计|总共|一共|共|总页数\s*(?:为|改为|设为)?|做一份|制作一份|生成一份)\s*(\d{1,3})\s*页")


async def plan_outline(request: OutlineRequest) -> OutlineReply:
    candidates = [request.message]
    if request.outline is None:
        candidates.extend(item.content for item in reversed(request.history) if item.role == "user")
    match = next((match for text in candidates if (match := TOTAL_PAGES.search(text))), None)
    payload = request.model_dump()
    history = [*request.history, Message(role="user", content=request.message)]
    payload["chart_pages"] = sorted(charts_from_history(history, int(match[1]) if match else MAX_CONTENT_SLIDES + 2))
    if match is None:
        return await request_json(OUTLINE_PROMPT, payload, OutlineReply, 2300)

    total = int(match[1])
    if not 3 <= total <= MAX_CONTENT_SLIDES + 2:
        raise HTTPException(422, "演示文稿支持 3 到 20 页，页数包含封面和目录。")
    expected = total - 2
    payload["required_content_pages"] = expected
    for _ in range(2):
        reply = await request_json(OUTLINE_PROMPT, payload, OutlineReply, 2300)
        if reply.outline is None or sum(len(section.topics) for section in reply.outline.sections) == expected:
            return reply
        payload["correction"] = f"用户要求总计 {total} 页。各 sections 内的 topics 加起来必须正好有 {expected} 个。"
    raise HTTPException(502, "大纲页数与要求不一致，可以重试或调整现有大纲。")


async def write_page_batch(
    context: dict,
    pages: list[dict],
    slots: asyncio.Semaphore,
) -> list[list[str]]:
    payload = {**context, "requested_pages": pages}
    expected = [page["page"] for page in pages]
    for _ in range(2):
        async with slots:
            reply = await request_json(
                COPY_PROMPT, payload, DeckCopy, len(pages) * 450 + 96,
                timeout_seconds=BATCH_TIMEOUT_SECONDS,
            )
        by_page = {page.page: page.points for page in reply.pages}
        if len(reply.pages) == len(expected) and by_page.keys() == set(expected):
            return [by_page[page] for page in expected]
        payload["correction"] = f"本批只包含页号 {expected}，每个页号必须恰好出现一次。"
    raise HTTPException(502, "生成内容与已确认的大纲页数不一致，可以重新生成。")


async def write_deck(
    request: GenerationRequest, previous: PresentationDocument | None = None,
) -> list[list[str]]:
    outline = request.confirmed_outline
    topics = [(section.title, topic) for section in outline.sections for topic in section.topics]
    pages = [{"page": index, "section": section, "title": title}
             for index, (section, title) in enumerate(topics, start=1)]
    reusable: dict[tuple[str, str], deque[list[str]]] = defaultdict(deque)
    if previous is not None:
        old_topics = [(section.title, topic) for section in previous.outline.sections for topic in section.topics]
        for topic, points in zip(old_topics, previous.points, strict=True):
            reusable[topic].append(points)
    result = {}
    requested = []
    for page, topic in zip(pages, topics, strict=True):
        if reusable[topic]:
            result[page["page"]] = reusable[topic].popleft()
        else:
            requested.append(page)
    context = {
        "outline": outline.model_dump(),
        "history": [message.model_dump() for message in request.history],
    }
    slots = asyncio.Semaphore(PARALLEL_BATCHES)
    try:
        async with asyncio.timeout(DECK_TIMEOUT_SECONDS), asyncio.TaskGroup() as group:
            batches = [
                group.create_task(write_page_batch(context, requested[start:start + PAGES_PER_BATCH], slots))
                for start in range(0, len(requested), PAGES_PER_BATCH)
            ]
    except* (HTTPException, TimeoutError) as errors:
        failure = errors.exceptions[0]
        if isinstance(failure, HTTPException) and failure.status_code != 504:
            raise failure from None
        if isinstance(failure, TimeoutError):
            logger.warning("PPT generation exceeded %ss for %s content slides", DECK_TIMEOUT_SECONDS, len(pages))
        raise HTTPException(504, "PPT 正文生成超时。大纲已保留，可以重新生成。") from None
    for page, points in zip(requested, (points for batch in batches for points in batch.result()), strict=True):
        result[page["page"]] = points
    return [result[page["page"]] for page in pages]
