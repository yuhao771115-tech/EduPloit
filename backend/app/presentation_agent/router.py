import re
from functools import lru_cache
from io import BytesIO
from pathlib import Path
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from fastapi.responses import FileResponse
from PIL import Image
from starlette.concurrency import run_in_threadpool

from app.presentation_agent import store, template_library
from app.presentation_agent.agent import plan_outline, write_deck
from app.presentation_agent.chart_input import charts_from_history, describe_chart, preserve_charts
from app.presentation_agent.design import apply_design, build_designed_slides
from app.presentation_agent.models import (
    CURRENT_DESIGN,
    ApplyTemplate,
    ConfirmOutline,
    EditSlideText,
    GenerationRequest,
    Message,
    Outline,
    OutlineReply,
    OutlineRequest,
    PresentationDocument,
    SavedMessage,
    SaveOutline,
    ThreadSummary,
    VersionSummary,
    WorkspaceMessage,
    apply_text_changes,
)
from app.presentation_agent.render import SLIDE_HEIGHT, SLIDE_WIDTH, Slide, build_slides, export_pptx
from app.presentation_agent.revision import revise_deck
from app.presentation_agent.template_library import ASSET_PATTERN, cover_path
from app.presentation_agent.template_render import build_template_slides
from app.presentation_agent.template_types import TemplateOption, TemplateStyle, TemplateSummary
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.models import Shape


router = APIRouter(prefix="/api/profile-demo/presentation", tags=["presentations"])
SignedInAccount = Annotated[Account, Depends(require_account)]


class DeckView(Shape):
    id: UUID
    version: int
    title: str
    width: int = SLIDE_WIDTH
    height: int = SLIDE_HEIGHT
    design_version: int
    template: TemplateSummary | None = None
    slides: list[Slide]


class WorkspaceView(ThreadSummary):
    revision: int
    outline: Outline | None
    messages: list[SavedMessage]
    versions: list[VersionSummary]
    deck: DeckView | None
    draft_changed: bool


class WorkspaceReply(Shape):
    workspace: WorkspaceView
    open_outline: bool = False
    template_hint: TemplateSummary | None = None


def slide_view(version: store.StoredVersion) -> DeckView:
    doc = version.document
    if doc.template is not None:
        slides = build_template_slides(doc, doc.template)
    elif doc.design_version == CURRENT_DESIGN:
        slides = build_designed_slides(doc)
    else:
        slides = build_slides(doc.outline, doc.points, agenda_title=doc.agenda_title)
    return DeckView(
        id=version.id, version=version.version, title=doc.outline.title, design_version=doc.design_version,
        template=template_summary(doc.template) if doc.template else None, slides=slides,
    )


def workspace_view(workspace: store.Workspace) -> WorkspaceView:
    return WorkspaceView(
        **workspace.model_dump(exclude={"latest"}),
        deck=slide_view(workspace.latest) if workspace.latest is not None else None,
        draft_changed=workspace.latest is not None and workspace.outline != workspace.latest.document.outline,
    )


def chat_history(workspace: store.Workspace) -> list[Message]:
    return [Message(role=item.role, content=item.content) for item in workspace.messages[-12:]]


def load_revision(account: Account, thread_id: UUID, revision: int) -> store.Workspace:
    workspace = store.get_workspace(account.id, thread_id)
    store.check_revision(workspace, revision)
    return workspace


def current_document(workspace: store.Workspace) -> PresentationDocument:
    if workspace.latest is None:
        raise HTTPException(409, "请先确认大纲并生成 PPT。")
    return workspace.latest.document


def template_summary(style: TemplateStyle) -> TemplateSummary:
    return TemplateSummary(slug=style.slug, name=style.name, version=style.version, tagline=style.tagline)


def require_template(slug: str) -> TemplateStyle:
    style = template_library.find_style(slug)
    if style is None:
        raise HTTPException(422, "该 PPT 风格暂不可用，请选择其他风格。")
    return style


@router.get("/templates")
def templates(account: SignedInAccount) -> list[TemplateOption]:
    return [
        TemplateOption.model_validate(style.model_dump(include=set(TemplateOption.model_fields)))
        for style in template_library.list_styles()
    ]


@lru_cache(maxsize=32)
def cover_thumbnail(file: Path) -> bytes:
    with Image.open(file) as image:
        image.thumbnail((420, 236), Image.Resampling.LANCZOS)
        output = BytesIO()
        image.convert("RGB").save(output, format="JPEG", quality=85)
        return output.getvalue()


@router.get("/templates/covers/{asset}")
def template_cover(asset: str, account: SignedInAccount, thumbnail: bool = False) -> Response:
    if not ASSET_PATTERN.fullmatch(asset):
        raise HTTPException(404, "未找到模板配图。")
    file = cover_path(asset)
    if not file.is_file():
        raise HTTPException(404, "未找到模板配图。")
    headers = {"Cache-Control": "private, max-age=31536000, immutable"}
    if thumbnail:
        return Response(cover_thumbnail(file), media_type="image/jpeg", headers=headers)
    return FileResponse(
        file, media_type="image/png" if file.suffix == ".png" else "image/jpeg",
        headers=headers,
    )


@router.get("/threads")
def list_threads(account: SignedInAccount) -> list[ThreadSummary]:
    return store.list_workspaces(account.id)


@router.post("/threads", status_code=201)
def start_thread(account: SignedInAccount) -> WorkspaceView:
    return workspace_view(store.create_workspace(account.id))


@router.get("/threads/{thread_id}")
def read_thread(thread_id: UUID, account: SignedInAccount) -> WorkspaceView:
    return workspace_view(store.get_workspace(account.id, thread_id))


@router.delete("/threads/{thread_id}", status_code=204)
def delete_thread(thread_id: UUID, account: SignedInAccount) -> None:
    store.delete_workspace(account.id, thread_id)


@router.put("/threads/{thread_id}/outline")
def save_outline(thread_id: UUID, request: SaveOutline, account: SignedInAccount) -> WorkspaceView:
    workspace = load_revision(account, thread_id, request.revision)
    if workspace.outline != request.outline:
        workspace = store.save_workspace(
            account.id, workspace, outline=request.outline, title=request.outline.title,
        )
    return workspace_view(workspace)


@router.post("/threads/{thread_id}/messages")
async def send_message(thread_id: UUID, request: WorkspaceMessage, account: SignedInAccount) -> WorkspaceReply:
    workspace = await run_in_threadpool(load_revision, account, thread_id, request.revision)
    history = chat_history(workspace)
    user_message = SavedMessage(role="user", content=request.message)
    if request.mode == "outline":
        current_outline = request.outline or workspace.outline
        reply = await plan_outline(OutlineRequest(message=request.message, outline=current_outline, history=history))
        chosen = reply.outline or current_outline
        title = chosen.title if chosen else (workspace.title if history else request.message[:60])
        hint = None
        if chosen:
            hint = await template_library.recommend_style(
                [message.content for message in history if message.role == "user"] + [request.message], chosen.title,
            )
        saved = await run_in_threadpool(
            store.save_workspace, account.id, workspace, outline=chosen, title=title,
            messages=[user_message, SavedMessage(role="assistant", content=reply.message)],
        )
        return WorkspaceReply(
            workspace=workspace_view(saved), open_outline=True, template_hint=template_summary(hint) if hint else None,
        )

    document = current_document(workspace)
    style_slug = template_library.selected_style_request(request.message)
    chart_updates = charts_from_history([user_message], len(document.points) + 2)
    if style_slug or chart_updates:
        style = await run_in_threadpool(require_template, style_slug) if style_slug else document.template
        if style is None:
            style = await template_library.recommend_style([], document.outline.title)
        if style is None:
            raise HTTPException(409, "PPT 模板库尚未配置，暂时无法套用图表版式。")
        points = list(document.points)
        for page, chart in chart_updates.items():
            existing = document.charts.get(page)
            if existing and points[page - 3] == describe_chart(existing):
                points[page - 3] = describe_chart(chart)
        updated = apply_design(document.model_copy(update={
            "template": style, "points": points, "charts": {**document.charts, **chart_updates},
        }))
        reply = "图表已根据你提供的数据更新。" if chart_updates else f"已应用{style.name}。"
        saved = await run_in_threadpool(
            store.save_workspace, account.id, workspace, outline=workspace.outline, title=workspace.title,
            messages=[user_message] if updated != document else [
                user_message, SavedMessage(role="assistant", content="当前成稿已包含这次设置。"),
            ],
            document=updated if updated != document else None, origin="ai", version_message=reply,
        )
        return WorkspaceReply(workspace=workspace_view(saved))
    plan, updated = await revise_deck(document, request.message, history, request.page)
    draft = plan.outline or (updated.outline if workspace.outline == document.outline else workspace.outline)
    if updated == document:
        reply = "已准备修改后的大纲。请检查并确认后生成新版。" if plan.outline else plan.message
        if not plan.outline and plan.pages:
            reply = "当前文字已符合这次要求，成稿保持原样。"
        saved = await run_in_threadpool(
            store.save_workspace, account.id, workspace, outline=draft, title=draft.title if draft else workspace.title,
            messages=[user_message, SavedMessage(role="assistant", content=reply)],
        )
    else:
        saved = await run_in_threadpool(
            store.save_workspace, account.id, workspace, outline=draft, title=updated.outline.title,
            messages=[user_message], document=updated, origin="ai",
            version_message="已按你的要求修改当前成稿，可以查看新版。",
        )
    return WorkspaceReply(workspace=workspace_view(saved), open_outline=plan.outline is not None)


async def generate_document(
    request: GenerationRequest, previous: PresentationDocument | None = None,
    recent: list[Message] | None = None,
) -> PresentationDocument:
    same_outline = previous is not None and previous.outline == request.confirmed_outline
    messages = [message.content for message in request.history if message.role == "user"]
    if request.template_id:
        style = await run_in_threadpool(require_template, request.template_id)
    elif previous and previous.template and not any(
        template_library.named_styles(message.content) != (None, set())
        for message in (recent or []) if message.role == "user"
    ):
        style = previous.template
    else:
        style = await template_library.recommend_style(messages, request.confirmed_outline.title)
    points = list(await write_deck(request, previous) if previous is not None else await write_deck(request))
    chart_history = recent if recent is not None else request.history
    carried_charts = preserve_charts(previous, request.confirmed_outline)
    supplied_charts = charts_from_history(chart_history, len(points) + 2)
    if style:
        for page, chart in supplied_charts.items():
            if carried_charts.get(page) != chart:
                points[page - 3] = describe_chart(chart)
    charts = {**carried_charts, **supplied_charts}
    return apply_design(PresentationDocument(
        outline=request.confirmed_outline, points=points, agenda_title=previous.agenda_title if previous else "目录",
        page_layouts=previous.page_layouts if same_outline else None,
        page_roles=previous.page_roles if same_outline else None, template=style, charts=charts,
    ))


@router.post("/threads/{thread_id}/decks", status_code=201)
async def generate_thread(thread_id: UUID, request: ConfirmOutline, account: SignedInAccount) -> WorkspaceView:
    workspace = await run_in_threadpool(load_revision, account, thread_id, request.revision)
    previous = workspace.latest.document if workspace.latest else None
    last_deck_reply = next(
        (index for index in range(len(workspace.messages) - 1, -1, -1) if workspace.messages[index].version is not None),
        -1,
    )
    document = await generate_document(
        GenerationRequest(confirmed_outline=request.confirmed_outline, history=chat_history(workspace), template_id=request.template_id),
        previous, workspace.messages[last_deck_reply + 1:],
    )
    if document == previous and workspace.outline == document.outline:
        return workspace_view(workspace)
    saved = await run_in_threadpool(
        store.save_workspace, account.id, workspace, outline=document.outline, title=document.outline.title,
        document=document, version_message="PPT 已生成，可以预览、修改或下载。",
    )
    return workspace_view(saved)


@router.put("/threads/{thread_id}/text")
def edit_slide_text(thread_id: UUID, request: EditSlideText, account: SignedInAccount) -> WorkspaceView:
    workspace = load_revision(account, thread_id, request.revision)
    document = current_document(workspace)
    try:
        updated = apply_text_changes(document, [request])
    except ValueError as error:
        raise HTTPException(422, str(error)) from error
    if updated == document:
        return workspace_view(workspace)
    draft = updated.outline if workspace.outline == document.outline else workspace.outline
    saved = store.save_workspace(
        account.id, workspace, outline=draft, title=updated.outline.title, document=updated, origin="manual",
    )
    return workspace_view(saved)


@router.post("/threads/{thread_id}/design")
def update_design(thread_id: UUID, request: ApplyTemplate, account: SignedInAccount) -> WorkspaceView:
    workspace = load_revision(account, thread_id, request.revision)
    document = current_document(workspace)
    style = require_template(request.template_id) if request.template_id else document.template
    if document.design_version == CURRENT_DESIGN and style == document.template:
        return workspace_view(workspace)
    updated = apply_design(document.model_copy(update={"template": style}))
    saved = store.save_workspace(
        account.id, workspace, outline=workspace.outline, title=workspace.title, document=updated,
        origin="manual", version_message=f"已为当前 PPT 应用{style.name if style else '新版式'}，可以查看新版。",
    )
    return workspace_view(saved)


@router.post("/outline")
async def outline(request: OutlineRequest, account: SignedInAccount) -> OutlineReply:
    return await plan_outline(request)


@router.post("/decks", status_code=201)
async def create_deck(request: GenerationRequest, account: SignedInAccount) -> DeckView:
    document = await generate_document(request)
    workspace = await run_in_threadpool(store.create_workspace, account.id)
    saved = await run_in_threadpool(
        store.save_workspace, account.id, workspace, outline=document.outline, title=document.outline.title,
        messages=[SavedMessage(role=item.role, content=item.content) for item in request.history],
        document=document, version_message="PPT 已生成，可以预览、修改或下载。",
    )
    if saved.latest is None:
        raise RuntimeError("Generated presentation was not returned by the store.")
    return slide_view(saved.latest)


@router.get("/decks/{deck_id}")
def read_deck(deck_id: UUID, account: SignedInAccount) -> DeckView:
    return slide_view(store.find_version(account.id, deck_id))


@router.get("/decks/{deck_id}/download")
def download(deck_id: UUID, account: SignedInAccount) -> Response:
    deck = slide_view(store.find_version(account.id, deck_id))
    title = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", deck.title).strip(" .") or "EduPloit 演示文稿"
    try:
        content = export_pptx(deck.slides, deck.title)
    except FileNotFoundError as error:
        raise HTTPException(503, "该版本的 PPT 模板素材暂不可用。") from error
    return Response(
        content=content,
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={"Content-Disposition": f"attachment; filename=eduploit-slides.pptx; filename*=UTF-8''{quote(title + '.pptx')}",
                 "Cache-Control": "private, no-store"},
    )
