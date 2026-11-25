import asyncio
import json
import logging
import math
import re
from pathlib import Path

from openai import AsyncOpenAI, OpenAIError
from sqlalchemy import text
from starlette.concurrency import run_in_threadpool

from app import database
from app.presentation_agent.template_types import TemplateStyle
from app.settings import get_settings


logger = logging.getLogger(__name__)
ASSET_PATTERN = re.compile(r"[a-f0-9]{64}\.(?:png|jpg)")
STYLE_ALIASES = {
    "minimal": ("简约风", "极简风", "简洁风", "minimalist"),
    "tech": ("科技风", "技术风", "未来科技风", "technology style"),
    "business": ("商务风", "商业风", "企业风", "business style"),
    "creative": ("创意风", "拼贴风", "creative style"),
    "ink": ("国风", "中式风", "水墨风", "ink wash"),
}
ALIASES = {alias: slug for slug, aliases in STYLE_ALIASES.items() for alias in aliases}
STYLE_WORDS = re.compile("|".join(map(re.escape, sorted(ALIASES, key=len, reverse=True))), re.I)
NEGATED = re.compile(r"(?:不要|别用|不用|避开|拒绝|不喜欢|不想要|取消|从|without|avoid|not)\s*(?:太\s*)?$", re.I)
STYLE_ONLY = re.compile(
    r"(?:麻烦|请|帮我)?\s*(?:把(?:整份|整个|当前)?\s*(?:PPT|演示文稿|风格|版式)?\s*)?"
    r"(?:换成|切换至|切换到|改成|改为|改用|换用|使用|用)?\s*"
    r"(?P<style>" + STYLE_WORDS.pattern + r")\s*(?:就好|即可|吧)?[。！!\s]*",
    re.I,
)


def cover_path(asset: str) -> Path:
    if not ASSET_PATTERN.fullmatch(asset):
        raise ValueError("Unknown template asset.")
    return get_settings().presentation_template_dir / "covers" / asset


def selected_style_request(message: str) -> str | None:
    match = STYLE_ONLY.fullmatch(message.strip())
    return ALIASES[match["style"].lower()] if match else None


def named_styles(message: str) -> tuple[str | None, set[str]]:
    chosen = None
    excluded: set[str] = set()
    for match in STYLE_WORDS.finditer(message):
        slug = ALIASES[match[0].lower()]
        if NEGATED.search(message[:match.start()]):
            excluded.add(slug)
            if chosen == slug:
                chosen = None
        else:
            chosen = slug
            excluded.discard(slug)
    return chosen, excluded


def list_styles() -> list[TemplateStyle]:
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT DISTINCT ON (slug) specification
            FROM presentation_templates
            ORDER BY slug, version DESC
        """)).scalars()
        return [TemplateStyle.model_validate(row) for row in rows]


def find_style(slug: str) -> TemplateStyle | None:
    with database.get_engine().connect() as connection:
        row = connection.execute(text("""
            SELECT specification FROM presentation_templates
            WHERE slug = :slug ORDER BY version DESC LIMIT 1
        """), {"slug": slug}).scalar_one_or_none()
    return TemplateStyle.model_validate(row) if row is not None else None


async def embed_styles(contents: list[str], *, timeout: float = 6) -> list[list[float]]:
    settings = get_settings()
    key = settings.dashscope_api_key.get_secret_value().strip() if settings.dashscope_api_key else ""
    if not key or settings.dashscope_embedding_dimensions != 1024:
        raise ValueError("模板索引需要配置百炼密钥和 1024 维嵌入模型。")
    async with asyncio.timeout(timeout):
        async with AsyncOpenAI(api_key=key, base_url=settings.dashscope_base_url, timeout=timeout, max_retries=0) as client:
            response = await client.embeddings.create(
                model=settings.dashscope_embedding_model, input=contents,
                dimensions=settings.dashscope_embedding_dimensions, encoding_format="float",
            )
    items = sorted(response.data, key=lambda item: item.index)
    if [item.index for item in items] != list(range(len(contents))):
        raise ValueError("模型返回的向量数量与文本数量不一致。")
    vectors = [item.embedding for item in items]
    if any(len(vector) != 1024 or not all(map(math.isfinite, vector)) or not any(vector) for vector in vectors):
        raise ValueError("模型返回了无效的模板向量。")
    return vectors


def nearest_style(vector: list[float], candidates: list[TemplateStyle]) -> TemplateStyle | None:
    versions = {style.slug: style for style in candidates}
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT slug, version,
                   embedding <=> CAST(:embedding AS vector) AS distance
            FROM presentation_templates
            WHERE slug = ANY(:slugs) AND embedding_model = :model
            ORDER BY distance, slug
        """), {
            "embedding": json.dumps(vector), "slugs": list(versions),
            "model": get_settings().dashscope_embedding_model,
        })
        for slug, version, _distance in rows:
            if versions[slug].version == version:
                return versions[slug]
    return None


async def recommend_style(user_messages: list[str], subject: str) -> TemplateStyle | None:
    styles = await run_in_threadpool(list_styles)
    if not styles:
        return None
    excluded: set[str] = set()
    selected = None
    for message in user_messages:
        explicit, denied = named_styles(message)
        excluded.update(denied)
        if selected in excluded:
            selected = None
        if explicit:
            selected = explicit
            excluded.discard(explicit)
    choices = [style for style in styles if style.slug not in excluded]
    if not choices:
        return None
    if explicit := next((style for style in choices if style.slug == selected), None):
        return explicit
    fallback = next((style for style in choices if style.slug == "minimal"), choices[0])
    if not user_messages:
        return fallback
    query = "演示文稿的主题和使用场景：" + subject + "\n视觉需求：" + "\n".join(user_messages[-4:])[-1600:]
    try:
        (vector,) = await embed_styles([query])
    except (OpenAIError, TimeoutError, ValueError) as error:
        logger.warning("PPT template recommendation used its default after %s", type(error).__name__)
        return fallback
    return await run_in_threadpool(nearest_style, vector, choices) or fallback
