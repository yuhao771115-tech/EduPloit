import asyncio
from dataclasses import dataclass, field
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException, Query
from starlette.concurrency import run_in_threadpool

from app import database
from app.profile_demo import onboarding_store
from app.profile_demo.accounts import Account, current_account, require_account, router as account_router
from app.profile_demo.activity import course_key, router as activity_router
from app.profile_demo.assessment import Assessment
from app.profile_demo.chat_profile import sync_chat_profile
from app.profile_demo.models import (
    INTERVIEW_DIMENSIONS,
    AcademicBackground,
    AnswerRequest,
    FeedbackPreferenceUpdate,
    InterviewView,
    ProfileResult,
    Question,
    Shape,
    Turn,
)
from app.profile_demo.qwen import generate_profile, next_question
from app.profile_demo.practice import read_assessment, router as practice_router
from app.profile_demo.suggestions import router as suggestions_router


router = APIRouter(prefix="/api/profile-demo", tags=["profile-demo"])
router.include_router(account_router)
router.include_router(practice_router)
router.include_router(activity_router)
router.include_router(suggestions_router)
MAX_TURNS = len(INTERVIEW_DIMENSIONS)
OptionalAccount = Annotated[Account | None, Depends(current_account)]
SignedInAccount = Annotated[Account, Depends(require_account)]


@dataclass
class Interview:
    question: Question
    id: UUID = field(default_factory=uuid4)
    history: list[Turn] = field(default_factory=list)
    profile: ProfileResult | None = None
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)

    def view(self) -> InterviewView:
        return InterviewView(
            id=self.id,
            question=self.question if self.profile is None else None,
            history=list(self.history),
            max_turns=MAX_TURNS,
            profile=self.profile,
        )


interviews: dict[UUID, Interview] = {}


class AccountView(Shape):
    username: str
    interview: InterviewView | None


@router.get("/me")
def account_view(account: SignedInAccount) -> AccountView:
    with database.get_engine().begin() as connection:
        saved = onboarding_store.read_interview(connection, account.id)
        if saved and saved.view.profile is not None and sync_chat_profile(connection, account.id):
            saved = onboarding_store.read_interview(connection, account.id)
    return AccountView(username=account.username, interview=saved.view if saved else None)


@router.get("/assessment")
def learning_assessment(account: SignedInAccount, course: Annotated[str | None, Query(max_length=80)] = None) -> Assessment:
    return read_assessment(account.id, course_key(course) if course else None)


def get_interview(session_id: UUID) -> Interview:
    interview = interviews.get(session_id)
    if interview is None:
        raise HTTPException(404, "未找到建档会话，请刷新页面后重试。")
    return interview


def get_saved_interview(session_id: UUID, account: Account) -> onboarding_store.SavedInterview:
    saved = onboarding_store.get_onboarding(account.id, session_id)
    if saved is None:
        raise HTTPException(404, "未找到建档会话，请刷新页面后重试。")
    return saved


def make_turn(question: Question, request: AnswerRequest) -> Turn:
    if request.skip:
        return Turn(question=question, selected=[], text="", skipped=True)

    option_labels = {option.id: option.label for option in question.options}
    if any(option_id not in option_labels for option_id in request.option_ids):
        raise HTTPException(422, "选择内容与当前问题不匹配。")
    selected = [option_labels[option_id] for option_id in dict.fromkeys(request.option_ids)]
    if len(selected) > 1 and not question.multiple:
        raise HTTPException(422, "这道题只能选择一项。可以另外填写说明。")
    text = request.text.strip()
    if not selected and not text:
        raise HTTPException(422, "请选择一项、填写回答，或点击「跳过」。")
    return Turn(question=question, selected=selected, text=text, skipped=False)


async def opening_question() -> Question:
    question = await next_question([], MAX_TURNS)
    if question is None:
        raise HTTPException(502, "Qwen 未生成开场问题，请重试。")
    return question


@router.post("/sessions", status_code=201)
async def start_interview() -> InterviewView:
    interview = Interview(question=await opening_question())
    interviews[interview.id] = interview
    return interview.view()


@router.post("/onboarding")
async def start_onboarding(account: SignedInAccount) -> InterviewView:
    saved = await run_in_threadpool(onboarding_store.get_onboarding, account.id)
    if saved is not None:
        return saved.view
    return await run_in_threadpool(onboarding_store.start_onboarding, account.id, await opening_question())


@router.delete("/sessions/{session_id}", status_code=204)
async def discard_interview(session_id: UUID) -> None:
    interviews.pop(session_id, None)


async def next_after_answer(view: InterviewView, request: AnswerRequest) -> tuple[Turn, Question | None, ProfileResult | None]:
    if view.question is None or view.question.id != request.question_id:
        raise HTTPException(409, "题目已更新，请继续当前对话。")
    turn = make_turn(view.question, request)
    history = [*view.history, turn]
    following = await next_question(history, MAX_TURNS) if len(history) < MAX_TURNS else None
    profile = await generate_profile(history) if following is None else None
    return turn, following, profile


@router.post("/sessions/{session_id}/answers")
async def answer(session_id: UUID, request: AnswerRequest, account: OptionalAccount) -> InterviewView:
    if account is not None:
        saved = await run_in_threadpool(get_saved_interview, session_id, account)
        turn, following, profile = await next_after_answer(saved.view, request)
        return await run_in_threadpool(
            onboarding_store.save_onboarding, account.id, saved, question=following, turn=turn, profile=profile,
        )

    interview = get_interview(session_id)
    async with interview.lock:
        turn, following, profile = await next_after_answer(interview.view(), request)
        if following is not None:
            interview.question = following
        interview.profile = profile
        interview.history.append(turn)
        return interview.view()


async def finish_profile(history: list[Turn]) -> ProfileResult:
    if not history:
        raise HTTPException(422, "至少回答一轮后可以生成画像。")
    return await generate_profile(history)


@router.post("/sessions/{session_id}/finish")
async def finish_interview(session_id: UUID, account: OptionalAccount) -> InterviewView:
    if account is not None:
        saved = await run_in_threadpool(get_saved_interview, session_id, account)
        if saved.view.profile is not None:
            return saved.view
        profile = await finish_profile(saved.view.history)
        return await run_in_threadpool(onboarding_store.save_onboarding, account.id, saved, profile=profile)

    interview = get_interview(session_id)
    async with interview.lock:
        if interview.profile is None:
            interview.profile = await finish_profile(interview.history)
        return interview.view()


def update_saved_profile(session_id: UUID, account: Account, changes: dict, reason: str) -> InterviewView:
    saved = get_saved_interview(session_id, account)
    if saved.view.profile is None:
        raise HTTPException(409, "请先完成建档，再修改画像。")
    updated = saved.view.profile.model_copy(update=changes)
    if updated == saved.view.profile:
        return saved.view
    return onboarding_store.save_onboarding(account.id, saved, profile=updated, reason=reason)


@router.put("/sessions/{session_id}/profile/academic-background")
async def update_academic_background(session_id: UUID, background: AcademicBackground, account: OptionalAccount) -> InterviewView:
    if account is not None:
        return await run_in_threadpool(
            update_saved_profile, session_id, account, {"academic_background": background}, "修改学业背景",
        )

    interview = get_interview(session_id)
    async with interview.lock:
        if interview.profile is None:
            raise HTTPException(409, "请先完成建档，再修改学业背景。")
        interview.profile = interview.profile.model_copy(update={"academic_background": background})
        return interview.view()


@router.put("/sessions/{session_id}/profile/feedback-preference")
def update_feedback_preference(session_id: UUID, request: FeedbackPreferenceUpdate, account: SignedInAccount) -> InterviewView:
    return update_saved_profile(session_id, account, {"feedback_preference": request.preference}, "修改学习反馈偏好")
