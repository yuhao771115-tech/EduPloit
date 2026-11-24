import re
from typing import Annotated
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Response
from starlette.concurrency import run_in_threadpool

from app.presentation_agent import store
from app.presentation_agent.agent import plan_outline, write_deck
from app.presentation_agent.models import (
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


def slide_view(version: store.StoredVersion) -> DeckView:
    doc = version.document
    return DeckView(
        id=version.id, version=version.version, title=doc.outline.title,
        slides=build_slides(doc.outline, doc.points, agenda_title=doc.agenda_title),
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


@router.get("/threads")
def list_threads(account: SignedInAccount) -> list[ThreadSummary]:
    return store.list_workspaces(account.id)


@router.post("/threads", status_code=201)
def start_thread(account: SignedInAccount) -> WorkspaceView:
    return workspace_view(store.create_workspace(account.id))


@router.get("/threads/{thread_id}")
def read_thread(thread_id: UUID, account: SignedInAccount) -> WorkspaceView:
    return workspace_view(store.get_workspace(account.id, thread_id))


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
        saved = await run_in_threadpool(
            store.save_workspace, account.id, workspace, outline=chosen, title=title,
            messages=[user_message, SavedMessage(role="assistant", content=reply.message)],
        )
        return WorkspaceReply(workspace=workspace_view(saved), open_outline=True)

    document = current_document(workspace)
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
) -> PresentationDocument:
    points = await write_deck(request, previous) if previous is not None else await write_deck(request)
    return PresentationDocument(
        outline=request.confirmed_outline, points=points, agenda_title=previous.agenda_title if previous else "目录",
    )


@router.post("/threads/{thread_id}/decks", status_code=201)
async def generate_thread(thread_id: UUID, request: ConfirmOutline, account: SignedInAccount) -> WorkspaceView:
    workspace = await run_in_threadpool(load_revision, account, thread_id, request.revision)
    previous = workspace.latest.document if workspace.latest else None
    document = await generate_document(
        GenerationRequest(confirmed_outline=request.confirmed_outline, history=chat_history(workspace)), previous,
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
    return Response(
        content=export_pptx(deck.slides, deck.title),
        media_type="application/vnd.openxmlformats-officedocument.presentationml.presentation",
        headers={"Content-Disposition": f"attachment; filename=eduploit-slides.pptx; filename*=UTF-8''{quote(title + '.pptx')}",
                 "Cache-Control": "private, no-store"},
    )
