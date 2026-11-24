import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel

from app.learning_chat.attachments import MAX_FILE_BYTES, MAX_FILES, Material, parse_material
from app.learning_chat.model import MAX_CONTEXT_IMAGES, ChatMode, generate_reply
from app.profile_demo.accounts import Account, require_account


router = APIRouter(prefix="/api/profile-demo/chat", tags=["learning-chat"])
SignedInAccount = Annotated[Account, Depends(require_account)]


class AttachmentView(BaseModel):
    name: str
    kind: str
    truncated: bool


class MessageView(BaseModel):
    role: str
    content: str
    attachments: list[AttachmentView] = []


class ThreadSummary(BaseModel):
    id: UUID
    title: str
    updated_at: datetime


class ThreadView(ThreadSummary):
    messages: list[MessageView]


@dataclass(frozen=True)
class Exchange:
    id: UUID
    question: str
    answer: str
    materials: tuple[Material, ...]


@dataclass
class Thread:
    owner: Account
    mode: ChatMode
    id: UUID = field(default_factory=uuid4)
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    exchanges: list[Exchange] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def summary(self) -> ThreadSummary:
        title = "新对话"
        if self.exchanges:
            first = self.exchanges[0]
            title = " ".join(first.question.split()) or first.materials[0].name
            if len(title) > 40:
                title = title[:39] + "…"
        return ThreadSummary(id=self.id, title=title, updated_at=self.updated_at)

    def view(self) -> ThreadView:
        messages = []
        for exchange in self.exchanges:
            messages.extend((
                MessageView(role="user", content=exchange.question, attachments=[
                    AttachmentView(name=item.name, kind=item.kind, truncated=item.truncated) for item in exchange.materials
                ]),
                MessageView(role="assistant", content=exchange.answer),
            ))
        return ThreadView(**self.summary().model_dump(), messages=messages)


threads: dict[UUID, Thread] = {}


def find_thread(mode: ChatMode, thread_id: UUID, account: Account) -> Thread:
    thread = threads.get(thread_id)
    if thread is None or thread.owner is not account or thread.mode != mode:
        raise HTTPException(404, "未找到这条对话，可能是服务已经重启。")
    return thread


@router.get("/{mode}/threads")
async def list_threads(mode: ChatMode, account: SignedInAccount) -> list[ThreadSummary]:
    owned = [thread.summary() for thread in threads.values()
             if thread.owner is account and thread.mode == mode and thread.exchanges]
    return sorted(owned, key=lambda thread: thread.updated_at, reverse=True)


@router.post("/{mode}/threads", status_code=201)
async def create_thread(mode: ChatMode, account: SignedInAccount) -> ThreadView:
    thread = Thread(mode=mode, owner=account)
    threads[thread.id] = thread
    return thread.view()


@router.get("/{mode}/threads/{thread_id}")
async def read_thread(mode: ChatMode, thread_id: UUID, account: SignedInAccount) -> ThreadView:
    return find_thread(mode, thread_id, account).view()


@router.post("/{mode}/threads/{thread_id}/turns")
async def send_turn(
    mode: ChatMode,
    thread_id: UUID,
    account: SignedInAccount,
    request_id: Annotated[UUID, Form()],
    message: Annotated[str, Form(max_length=4000)] = "",
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> ThreadView:
    thread = find_thread(mode, thread_id, account)
    message = message.strip()
    uploads = files or []
    if uploads and mode != "tutor":
        raise HTTPException(422, "上传资料请使用课程辅导智能体。")
    if not message and not uploads:
        raise HTTPException(422, "请填写问题或添加资料。")
    if len(uploads) > MAX_FILES:
        raise HTTPException(422, "每次最多上传 4 个文件。")

    async with thread.lock:
        if any(exchange.id == request_id for exchange in thread.exchanges):
            return thread.view()
        try:
            materials = tuple([
                await asyncio.to_thread(parse_material, upload.filename or "", await upload.read(MAX_FILE_BYTES + 1))
                for upload in uploads
            ])
        except ValueError as error:
            raise HTTPException(422, str(error)) from error
        if sum(len(item.images) for item in materials) > MAX_CONTEXT_IMAGES:
            raise HTTPException(422, "本条消息的图片与扫描页合计超过 4 张，请拆分后再发。")

        history = [(item.question, item.answer) for item in thread.exchanges[-4:]]
        prior = [material for item in reversed(thread.exchanges) for material in item.materials]
        prompt = message or "请概述我本轮上传的资料，并指出可以从哪些问题开始学习。"
        answer = await generate_reply(mode, prompt, history, [*materials, *prior])
        thread.exchanges.append(Exchange(request_id, message, answer, materials))
        thread.updated_at = datetime.now(UTC)
        return thread.view()
