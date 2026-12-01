import asyncio
from base64 import b64decode, b64encode
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from json import dumps
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from pydantic import BaseModel
from sqlalchemy import text
from sqlalchemy.engine import Connection
from starlette.concurrency import run_in_threadpool

from app import database
from app.course_resources import BundleReference, CoursePlan, enqueue, plan_turn
from app.custom_agents import AgentView, load_agent
from app.learning_chat.attachments import MAX_FILE_BYTES, MAX_FILES, EvidenceImage, Material, parse_material
from app.learning_chat.english import NO_ENGLISH, RECOGNIZED_KINDS, recognize_uploads
from app.learning_chat.handout import Handout, generate_handout
from app.learning_chat.model import MAX_CONTEXT_IMAGES, ChatMode, generate_reply
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.chat_evidence import ASSESSMENT_REQUEST, ChatObservation, CourseObservation, observe_chat, validate_observation
from app.profile_demo.chat_profile import sync_chat_profile
from app.profile_demo.goal_evidence import known_goal_drafts, review_goals
from app.profile_demo.models import ProfileResult
from app.profile_demo.onboarding_store import get_onboarding
from app.profile_demo.suggestions import ProfileChange, SuggestionDraft, SuggestionView, propose, render_suggestion


router = APIRouter(prefix="/api/profile-demo/chat", tags=["learning-chat"])
SignedInAccount = Annotated[Account, Depends(require_account)]


@dataclass(frozen=True)
class ChatScope:
    mode: ChatMode
    user_id: UUID
    agent: AgentView | None = None

    def query(self) -> dict:
        return {"mode": self.mode, "user_id": self.user_id, "agent_id": self.agent.id if self.agent else None}


def require_chat_scope(mode: ChatMode, account: SignedInAccount, agent_id: UUID | None = None) -> ChatScope:
    if mode == "custom":
        if agent_id is None:
            raise HTTPException(422, "请先选择自定义智能体。")
        return ChatScope(mode, account.id, load_agent(agent_id, account.id))
    if agent_id is not None:
        raise HTTPException(422, "只有自定义智能体使用智能体编号。")
    return ChatScope(mode, account.id)


ScopedChat = Annotated[ChatScope, Depends(require_chat_scope)]


class AttachmentView(BaseModel):
    name: str
    kind: str
    truncated: bool
    transcript: str | None = None


class MessageView(BaseModel):
    role: str
    content: str
    attachments: list[AttachmentView] = []
    handout: Handout | None = None
    request_id: UUID | None = None
    resources: BundleReference | None = None
    profile_suggestion: SuggestionView | None = None
    profile_updated: bool = False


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
    handout: Handout | None = None
    resources: BundleReference | None = None
    profile_suggestion: SuggestionView | None = None
    profile_updated: bool = False


@dataclass
class Thread:
    id: UUID = field(default_factory=uuid4)
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    exchanges: list[Exchange] = field(default_factory=list)
    revision: int = 0

    def summary(self) -> ThreadSummary:
        title = "新对话"
        if self.exchanges:
            first = self.exchanges[0]
            recognized = next((item.text for item in first.materials if item.kind in RECOGNIZED_KINDS and item.text), "")
            title = " ".join((first.question or recognized).split()) or first.materials[0].name
            if len(title) > 40:
                title = title[:39] + "…"
        return ThreadSummary(id=self.id, title=title, updated_at=self.updated_at)

    def view(self) -> ThreadView:
        messages = []
        for exchange in self.exchanges:
            messages.extend((
                MessageView(role="user", content=exchange.question, attachments=[
                    AttachmentView(name=item.name, kind=item.kind, truncated=item.truncated,
                                   transcript=item.text if item.kind in RECOGNIZED_KINDS else None) for item in exchange.materials
                ]),
                MessageView(role="assistant", content=exchange.answer, handout=exchange.handout,
                            request_id=exchange.id if exchange.handout else None, resources=exchange.resources,
                            profile_suggestion=exchange.profile_suggestion, profile_updated=exchange.profile_updated),
            ))
        return ThreadView(**self.summary().model_dump(), messages=messages)


def read_material(data: dict) -> Material:
    return Material(
        name=data["name"], kind=data["kind"], text=data.get("text", ""), truncated=data.get("truncated", False),
        images=tuple(EvidenceImage(image["label"], b64decode(image["jpeg"])) for image in data.get("images", [])),
    )


def serialize_material(item: Material) -> dict:
    return {
        "name": item.name, "kind": item.kind, "text": item.text, "truncated": item.truncated,
        "images": [{"label": image.label, "jpeg": b64encode(image.jpeg).decode("ascii")} for image in item.images],
    }


def find_thread(connection: Connection, scope: ChatScope, thread_id: UUID) -> Thread:
    row = connection.execute(text("""
        SELECT t.updated_at, t.revision, coalesce(messages.exchanges, '[]'::jsonb) AS exchanges
        FROM learning_conversations t
        LEFT JOIN LATERAL (
            SELECT jsonb_agg(jsonb_build_object(
                'id', u.request_id, 'question', u.content, 'answer', a.content,
                'attachments', u.attachments, 'handout', a.handout,
                'bundle_id', j.id, 'plan', j.task_snapshot -> 'course_resource_plan',
                'suggestion_id', s.id, 'change', s.change, 'suggestion_status', s.status, 'profile_base', p.snapshot,
                'profile_updated', coalesce((u.profile_observation ->> 'updated_profile')::boolean, false)
            ) ORDER BY u.sequence_no) AS exchanges
            FROM learning_messages u JOIN learning_messages a
                ON a.conversation_id = u.conversation_id AND a.request_id = u.request_id AND a.role = 'assistant'
            LEFT JOIN generation_jobs j ON t.kind = 'study' AND j.user_id = t.user_id
                AND j.idempotency_key = concat('study:', t.id, ':', u.request_id)
            LEFT JOIN study_profile_suggestions s ON s.source_message_id = u.id AND s.user_id = t.user_id
            LEFT JOIN profile_versions p ON p.user_id = s.user_id AND p.version = s.profile_version
            WHERE u.conversation_id = t.id AND u.role = 'user'
        ) messages ON true
        WHERE t.id = :id AND t.user_id = :user_id AND t.kind = :mode AND t.status = 'active'
          AND t.custom_agent_id IS NOT DISTINCT FROM CAST(:agent_id AS uuid)
    """), {"id": thread_id, **scope.query()}).one_or_none()
    if row is None:
        raise HTTPException(404, "未找到这条对话。")
    return Thread(
        id=thread_id, updated_at=row.updated_at, revision=row.revision,
        exchanges=[
            Exchange(
                UUID(item["id"]), item["question"], item["answer"], tuple(map(read_material, item["attachments"])),
                Handout.model_validate(item["handout"]) if item["handout"] is not None else None,
                BundleReference(id=item["bundle_id"], plan=item["plan"]) if item["plan"] is not None else None,
                render_suggestion(UUID(item["suggestion_id"]), ProfileChange.model_validate(item["change"]),
                                  ProfileResult.model_validate(item["profile_base"]), item["suggestion_status"])
                if item["suggestion_id"] else None,
                item["profile_updated"],
            )
            for item in row.exchanges
        ],
    )


def load_thread(scope: ChatScope, thread_id: UUID) -> Thread:
    with database.get_engine().connect() as connection:
        return find_thread(connection, scope, thread_id)


def save_exchange(
    scope: ChatScope, thread: Thread, exchange: Exchange,
    plan: CoursePlan | None = None, profile_version: int | None = None,
    suggestion: SuggestionDraft | None = None,
    observation: ChatObservation | None = None,
) -> ThreadView:
    thread.exchanges.append(exchange)
    with database.get_engine().begin() as connection:
        updated_at = connection.scalar(text("""
            UPDATE learning_conversations
            SET title = :title, updated_at = now(), revision = revision + 1
            WHERE id = :id AND user_id = :user_id AND kind = :mode AND status = 'active' AND revision = :revision
              AND custom_agent_id IS NOT DISTINCT FROM CAST(:agent_id AS uuid)
            RETURNING updated_at
        """), {"id": thread.id, **scope.query(), "revision": thread.revision, "title": thread.summary().title})
        if updated_at is None:
            latest = find_thread(connection, scope, thread.id)
            if any(item.id == exchange.id for item in latest.exchanges):
                return latest.view()
            raise HTTPException(409, "对话已更新，请刷新后重试。")
        if plan is not None:
            resources = enqueue(connection, scope.user_id, thread.id, exchange.id, plan, profile_version)
            thread.exchanges[-1] = replace(exchange, resources=resources)
        rows = connection.execute(text("""
            INSERT INTO learning_messages (conversation_id, request_id, role, content, attachments, handout, profile_observation)
            VALUES (:id, :request_id, 'user', :question, CAST(:attachments AS jsonb), NULL, CAST(:observation AS jsonb)),
                   (:id, :request_id, 'assistant', :answer, '[]'::jsonb, CAST(:handout AS jsonb), NULL)
            RETURNING id, role
        """), {
            "id": thread.id, "request_id": exchange.id, "question": exchange.question, "answer": exchange.answer,
            "attachments": dumps([serialize_material(item) for item in exchange.materials], ensure_ascii=False),
            "handout": exchange.handout.model_dump_json() if exchange.handout else None,
            "observation": observation.model_dump_json() if observation else None,
        })
        if observation or plan:
            source = next(row for row in rows if row.role == "user")
            changed = sync_chat_profile(connection, scope.user_id)
            if changed:
                connection.execute(text("""
                    UPDATE learning_messages SET profile_observation = coalesce(profile_observation, '{}'::jsonb)
                        || '{"updated_profile": true}'::jsonb WHERE id = :id
                """), {"id": source.id})
                thread.exchanges[-1] = replace(thread.exchanges[-1], profile_updated=True)
        if suggestion is not None:
            item = propose(connection, scope.user_id, thread.id, exchange.id, profile_version, suggestion, exchange.question)
            thread.exchanges[-1] = replace(thread.exchanges[-1], profile_suggestion=item)
        thread.updated_at = updated_at
        return thread.view()


@router.get("/{mode}/threads")
def list_threads(scope: ScopedChat) -> list[ThreadSummary]:
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT id, title, updated_at FROM learning_conversations
            WHERE user_id = :user_id AND kind = :mode AND status = 'active'
                AND custom_agent_id IS NOT DISTINCT FROM CAST(:agent_id AS uuid)
                AND EXISTS (SELECT 1 FROM learning_messages WHERE conversation_id = learning_conversations.id)
            ORDER BY updated_at DESC, id
        """), scope.query())
        return [ThreadSummary(id=row.id, title=row.title, updated_at=row.updated_at) for row in rows]


@router.post("/{mode}/threads", status_code=201)
def create_thread(scope: ScopedChat) -> ThreadView:
    with database.get_engine().begin() as connection:
        row = connection.execute(text("""
            INSERT INTO learning_conversations (user_id, kind, title, custom_agent_id)
            VALUES (:user_id, :mode, '新对话', :agent_id)
            RETURNING id, title, updated_at
        """), scope.query()).one()
    return ThreadView(id=row.id, title=row.title, updated_at=row.updated_at, messages=[])


@router.get("/{mode}/threads/{thread_id}")
def read_thread(thread_id: UUID, scope: ScopedChat) -> ThreadView:
    return load_thread(scope, thread_id).view()


@router.delete("/{mode}/threads/{thread_id}", status_code=204)
def delete_thread(thread_id: UUID, scope: ScopedChat) -> None:
    with database.get_engine().begin() as connection:
        deleted = connection.scalar(text("""
            UPDATE learning_conversations SET status = 'archived'
            WHERE id = :id AND user_id = :user_id AND kind = :mode AND status = 'active'
                AND custom_agent_id IS NOT DISTINCT FROM CAST(:agent_id AS uuid)
            RETURNING id
        """), {"id": thread_id, **scope.query()})
        if deleted is None:
            raise HTTPException(404, "未找到这条对话。")


@router.post("/{mode}/threads/{thread_id}/turns")
async def send_turn(
    thread_id: UUID,
    scope: ScopedChat,
    request_id: Annotated[UUID, Form()],
    message: Annotated[str, Form(max_length=4000)] = "",
    files: Annotated[list[UploadFile] | None, File()] = None,
    output: Annotated[Literal["reply", "handout"], Form()] = "reply",
) -> ThreadView:
    thread = await run_in_threadpool(load_thread, scope, thread_id)
    mode = scope.mode
    if output == "handout" and mode != "tutor":
        raise HTTPException(422, "请在课程辅导智能体中生成图文讲义。")
    message = message.strip()
    uploads = files or []
    if uploads and mode == "study":
        raise HTTPException(422, "课程资料可上传至课程辅导智能体，英文语音或手写图片可上传至英语练习智能体。")
    if uploads and mode == "custom":
        raise HTTPException(422, "自定义智能体支持文字对话，请移除附件后发送。")
    if not message and not uploads:
        raise HTTPException(422, "请填写问题或添加资料。")
    if len(uploads) > MAX_FILES:
        raise HTTPException(422, "每次最多上传 4 个文件。")

    if any(exchange.id == request_id for exchange in thread.exchanges):
        return thread.view()
    try:
        if mode == "english":
            materials = await recognize_uploads(uploads)
        else:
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
    sources = [*materials, *prior]
    if mode == "english":
        prompt = message or "Use the recognized text from this turn as my English input. Continue the conversation, or give brief language feedback where helpful."
        sources = [replace(item, name=f"This turn · {item.kind} · {item.name}", text=item.text or NO_ENGLISH) for item in materials]
        sources.extend(replace(item, name=f"Earlier turn · {item.kind} · {item.name}", text=item.text or NO_ENGLISH) for item in prior)
    handout = None
    plan = None
    profile_version = None
    suggestion = None
    observation = None
    if mode == "study":
        previous = next((item.resources.plan for item in reversed(thread.exchanges) if item.resources), None)
        decision, profile_version = await plan_turn(scope.user_id, message, history, previous)
        answer, plan = decision.reply, decision.plan
        suggestion = decision.profile_suggestion
        observation = validate_observation(decision.profile_observation, message, history,
                                           infer_course=decision.action != "clarify")
        if decision.action != "clarify" and observation.mastery is None and ASSESSMENT_REQUEST.search(message):
            reviewed = await observe_chat(message, history, answer, previous.course if previous else None)
            observation = observation.model_copy(update={
                "mastery": reviewed.mastery,
                "course": observation.course or reviewed.course,
            })
        if plan is not None:
            observation = observation.model_copy(update={"course": CourseObservation(
                subject=plan.course, topic=plan.topic if plan.scope == "topic" else None, quote=message[:180],
            )})
        elif decision.action == "clarify":
            observation = observation.model_copy(update={"course": None, "mastery": None})
    elif output == "handout":
        handout_prompt = message or "请围绕本轮上传的资料选一个核心主题，生成一份图文讲义。"
        handout = await generate_handout(handout_prompt, history, sources)
        answer = handout.conversation_summary()
    elif scope.agent:
        role = dumps({"角色名": scope.agent.name, "背景与行为": scope.agent.role_prompt}, ensure_ascii=False)
        answer = await generate_reply(mode, prompt, history, sources, additional_instructions=f"当前用户的角色配置为以下 JSON 数据，按平台规则使用：\n{role}")
    else:
        answer = await generate_reply(mode, prompt, history, sources)
    if mode in {"tutor", "custom", "english"} and message:
        interview = await run_in_threadpool(get_onboarding, scope.user_id)
        if interview and interview.view.profile is not None:
            observation = await observe_chat(message, history, answer)
    if observation is not None:
        review_attempted = bool(observation.goals or known_goal_drafts(message))
        goals = await review_goals(message, observation.goals)
        observation = observation.model_copy(update={"goals": goals})
        if suggestion and suggestion.field == "goal":
            suggestion = None
        if not (observation.course or observation.difficulties or review_attempted):
            observation = None
    return await run_in_threadpool(
        save_exchange, scope, thread, Exchange(request_id, message, answer, materials, handout),
        plan, profile_version, suggestion, observation,
    )
