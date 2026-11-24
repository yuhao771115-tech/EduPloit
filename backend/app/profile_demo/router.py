import asyncio
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException

from app.profile_demo.accounts import Account, current_account, require_account, router as account_router
from app.profile_demo.assessment import Assessment, evaluate
from app.profile_demo.models import (
    INTERVIEW_DIMENSIONS,
    AcademicBackground,
    AnswerRequest,
    InterviewView,
    ProfileResult,
    Question,
    Shape,
    Turn,
)
from app.profile_demo.qwen import generate_profile, next_question
from app.profile_demo.practice import router as practice_router


router = APIRouter(prefix="/api/profile-demo", tags=["profile-demo"])
router.include_router(account_router)
router.include_router(practice_router)
MAX_TURNS = len(INTERVIEW_DIMENSIONS)
OptionalAccount = Annotated[Account | None, Depends(current_account)]
SignedInAccount = Annotated[Account, Depends(require_account)]


@dataclass
class Interview:
    question: Question
    owner: Account | None = None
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
async def account_view(account: SignedInAccount) -> AccountView:
    interview = interviews.get(account.interview_id) if account.interview_id else None
    return AccountView(username=account.username, interview=interview.view() if interview else None)


@router.get("/assessment")
async def learning_assessment(account: SignedInAccount) -> Assessment:
    return evaluate(account.evidence, account.plan_steps, datetime.now(UTC))


def get_interview(session_id: UUID, account: Account | None) -> Interview:
    interview = interviews.get(session_id)
    if interview is None or interview.owner is not account:
        raise HTTPException(404, "未找到建档会话，请刷新页面后重试。")
    return interview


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


async def create_interview(owner: Account | None = None) -> Interview:
    question = await next_question([], MAX_TURNS)
    if question is None:
        raise HTTPException(502, "Qwen 未生成开场问题，请重试。")
    interview = Interview(question=question, owner=owner)
    interviews[interview.id] = interview
    return interview


@router.post("/sessions", status_code=201)
async def start_interview() -> InterviewView:
    return (await create_interview()).view()


@router.post("/onboarding")
async def start_onboarding(account: SignedInAccount) -> InterviewView:
    async with account.lock:
        if account.interview_id is not None:
            return get_interview(account.interview_id, account).view()
        interview = await create_interview(account)
        account.interview_id = interview.id
        return interview.view()


@router.delete("/sessions/{session_id}", status_code=204)
async def discard_interview(session_id: UUID) -> None:
    interview = interviews.get(session_id)
    if interview is not None and interview.owner is None:
        interviews.pop(session_id)


@router.post("/sessions/{session_id}/answers")
async def answer(session_id: UUID, request: AnswerRequest, account: OptionalAccount) -> InterviewView:
    interview = get_interview(session_id, account)
    async with interview.lock:
        if interview.profile is not None or interview.question.id != request.question_id:
            raise HTTPException(409, "题目已更新，请继续当前对话。")

        turn = make_turn(interview.question, request)
        history = [*interview.history, turn]
        following = await next_question(history, MAX_TURNS) if len(history) < MAX_TURNS else None
        if following is None:
            interview.profile = await generate_profile(history)
        else:
            interview.question = following
        interview.history = history
        return interview.view()


@router.post("/sessions/{session_id}/finish")
async def finish_interview(session_id: UUID, account: OptionalAccount) -> InterviewView:
    interview = get_interview(session_id, account)
    async with interview.lock:
        if interview.profile is None:
            if not interview.history:
                raise HTTPException(422, "至少回答一轮后可以生成画像。")
            interview.profile = await generate_profile(interview.history)
        return interview.view()


@router.put("/sessions/{session_id}/profile/academic-background")
async def update_academic_background(session_id: UUID, background: AcademicBackground, account: OptionalAccount) -> InterviewView:
    interview = get_interview(session_id, account)
    async with interview.lock:
        if interview.profile is None:
            raise HTTPException(409, "请先完成建档，再修改学业背景。")
        interview.profile = interview.profile.model_copy(update={"academic_background": background})
        return interview.view()
