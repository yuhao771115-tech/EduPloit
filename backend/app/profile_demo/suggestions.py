import re
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import StringConstraints
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import database
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.models import FeedbackPreference, LearningTime, ProfileResult, Shape
from app.profile_demo.onboarding_store import write_profile


router = APIRouter(prefix="/profile-suggestions", tags=["profile-activity"])
SignedIn = Annotated[Account, Depends(require_account)]
FieldKey = Literal["major", "year", "tools", "goal", "learning_time", "resource", "interest", "feedback"]
Short = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
SuggestionStatus = Literal["pending", "accepted", "dismissed"]
FIELDS = {
    "major": "专业", "year": "年级", "tools": "常用工具", "goal": "近期学习目标",
    "learning_time": "常规学习时间", "resource": "首选资源", "interest": "应用兴趣", "feedback": "学习反馈偏好",
}
PREFERENCES = {
    "图文讲义": ("讲义", "图文"),
    "知识图谱": ("图谱", "图解", "先看图"),
    "讲解视频": ("视频", "微课"),
    "拓展阅读": ("阅读", "导读"),
}
FEEDBACK: dict[str, FeedbackPreference] = {"先给提示": "hint_first", "指出错因": "explain_mistake", "分步讲解": "walkthrough"}
LONG_TERM = re.compile(r"以后|平时|通常|一贯|每次|每天|每周|今后|长期|这学期|近期|现在|改成|常用|最喜欢")
PERIODS = {"每次": "每次", "每天": "每天", "每周": "每周"}


class SuggestionDraft(Shape):
    field: FieldKey
    value: Short
    quote: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=160)]


class ProfileChange(Shape):
    field: FieldKey
    value: Short
    quote: str
    time: LearningTime | None = None


class SuggestionView(Shape):
    id: UUID
    field: str
    before: str
    after: str
    quote: str
    status: SuggestionStatus


class Resolution(Shape):
    action: Literal["accept", "dismiss"]


def validate_draft(draft: SuggestionDraft | None, message: str) -> ProfileChange | None:
    if draft is None or draft.quote not in message:
        return None
    quote = draft.quote
    source = next((clause for clause in re.split(r"[。！？；\n]", message) if quote in clause), quote)
    if re.search(r"不想|不再|不喜欢|不需要|没想|并非|不是|假如|如果|今天|这次|本轮|只想", source):
        return None
    if draft.field not in {"major", "year"} and not LONG_TERM.search(quote):
        return None
    value = draft.value
    if draft.field == "learning_time":
        match = re.search(r"(每次|每天|每周)[^，。；！？]{0,12}?(半小时|一小时|[0-9]{1,4}\s*(?:分钟|小时))", quote)
        if not match:
            return None
        period, length = match.groups()
        if length in {"半小时", "一小时"}:
            minutes = 30 if length == "半小时" else 60
        else:
            minutes = int(re.match(r"[0-9]+", length).group()) * (60 if "小时" in length else 1)
        if not 1 <= minutes <= {"每次": 1440, "每天": 1440, "每周": 10080}[period]:
            return None
        return ProfileChange(field=draft.field, value=f"{period} {minutes} 分钟", quote=quote,
                             time=LearningTime(minutes=minutes, period=period))
    if draft.field == "resource":
        if value not in PREFERENCES or not any(alias in quote for alias in PREFERENCES[value]):
            return None
    elif value not in quote or (draft.field == "feedback" and value not in FEEDBACK):
        return None
    return ProfileChange(field=draft.field, value=value, quote=quote)


def summarize(profile: ProfileResult, field: FieldKey) -> object:
    if field in {"major", "year", "tools"}:
        return getattr(profile.academic_background, field)
    if field == "learning_time":
        return profile.learning_time
    if field == "resource":
        return profile.resource_preferences.first_choice
    if field == "goal":
        return profile.learning_goals
    if field == "interest":
        return profile.application_interests.themes
    return profile.feedback_preference


def apply_change(profile: ProfileResult, change: ProfileChange) -> ProfileResult:
    field, value = change.field, change.value
    if field in {"major", "year", "tools"}:
        update = {"academic_background": profile.academic_background.model_copy(update={field: value})}
    elif field == "learning_time":
        update = {"learning_time": change.time}
    elif field == "resource":
        preferences = profile.resource_preferences
        update = {"resource_preferences": preferences.model_copy(update={
            "first_choice": value, "formats": list(dict.fromkeys([value, *preferences.formats])),
        })}
    elif field == "goal":
        goals = profile.learning_goals
        if value in {*goals.selected, *goals.current_courses, goals.other, *(item.label for item in goals.recent)}:
            return profile
        if len(goals.recent) + len(set([*goals.selected, *goals.current_courses, *([goals.other] if goals.other else [])])) >= 5:
            raise HTTPException(409, "近期目标已满，请在个人信息中核对现有目标。")
        update = {"learning_goals": goals.model_copy(update={"selected": [*goals.selected, value]})}
    elif field == "interest":
        interests = profile.application_interests
        update = {"application_interests": interests.model_copy(update={
            "themes": list(dict.fromkeys([*interests.themes, value])),
        })}
    else:
        update = {"feedback_preference": FEEDBACK[value]}
    return ProfileResult.model_validate({**profile.model_dump(), **update})


def display(profile: ProfileResult, field: FieldKey) -> str:
    value = summarize(profile, field)
    if field == "learning_time":
        if value.minutes is not None and value.period is not None:
            return f"{value.period} {value.minutes} 分钟"
        return "时长不固定" if value.uncertain else "未设置"
    if field == "goal":
        return "、".join(filter(None, [*(item.label for item in value.recent), *value.selected, *value.current_courses, value.other])) or "未设置"
    if field == "interest":
        return "、".join(value) or "未设置"
    if field == "feedback":
        return next((label for label, code in FEEDBACK.items() if code == value), "未设置")
    return value or "未设置"


def render_suggestion(identifier: UUID, change: ProfileChange, base: ProfileResult, status: SuggestionStatus) -> SuggestionView:
    after = f"新增「{change.value}」" if change.field in {"goal", "interest"} else change.value
    return SuggestionView(id=identifier, field=FIELDS[change.field], before=display(base, change.field),
                          after=after, quote=change.quote, status=status)


def propose(connection: Connection, user_id: UUID, thread_id: UUID, request_id: UUID, version: int | None,
            draft: SuggestionDraft | None, message: str) -> SuggestionView | None:
    change = validate_draft(draft, message)
    if change is None or version is None:
        return None
    params = {"owner": user_id, "thread": thread_id, "request": request_id, "version": version,
              "change": change.model_dump_json()}
    snapshot = connection.scalar(text("""
        SELECT snapshot FROM profile_versions WHERE user_id = :owner AND version = :version
    """), params)
    if snapshot is None:
        return None
    base = ProfileResult.model_validate(snapshot)
    try:
        if apply_change(base, change) == base:
            return None
    except HTTPException:
        return None
    identifier = connection.scalar(text("""
        INSERT INTO study_profile_suggestions (user_id, source_message_id, profile_version, change)
        SELECT :owner, id, :version, CAST(:change AS jsonb) FROM learning_messages
        WHERE conversation_id = :thread AND request_id = :request AND role = 'user'
        RETURNING id
    """), params)
    return render_suggestion(identifier, change, base, "pending")


@router.get("")
def list_suggestions(account: SignedIn) -> list[SuggestionView]:
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT s.id, s.change, s.status, p.snapshot FROM study_profile_suggestions s
            JOIN profile_versions p ON p.user_id = s.user_id AND p.version = s.profile_version
            WHERE s.user_id = :owner ORDER BY s.created_at DESC, s.id LIMIT 25
        """), {"owner": account.id})
        return [render_suggestion(row.id, ProfileChange.model_validate(row.change),
                                  ProfileResult.model_validate(row.snapshot), row.status) for row in rows]


@router.post("/{suggestion_id}")
def resolve_suggestion(suggestion_id: UUID, data: Resolution, account: SignedIn) -> SuggestionView:
    params = {"id": suggestion_id, "owner": account.id}
    with database.get_engine().begin() as connection:
        row = connection.execute(text("""
            SELECT s.id, s.change, s.status, p.snapshot FROM study_profile_suggestions s
            JOIN profile_versions p ON p.user_id = s.user_id AND p.version = s.profile_version
            WHERE s.id = :id AND s.user_id = :owner FOR UPDATE OF s
        """), params).one_or_none()
        if row is None:
            raise HTTPException(404, "未找到这条画像建议。")
        change = ProfileChange.model_validate(row.change)
        base = ProfileResult.model_validate(row.snapshot)
        if row.status != "pending":
            return render_suggestion(row.id, change, base, row.status)
        status: SuggestionStatus = "dismissed"
        if data.action == "accept":
            interview = connection.scalar(text("""
                SELECT id FROM profile_interviews WHERE user_id = :owner AND status = 'completed'
                ORDER BY created_at DESC, id DESC LIMIT 1 FOR UPDATE
            """), params)
            if interview is None:
                raise HTTPException(409, "请先完成建档。")
            snapshot = connection.scalar(text("""
                SELECT p.snapshot FROM learner_profiles l
                JOIN profile_versions p ON p.user_id = l.user_id AND p.version = l.current_version
                WHERE l.user_id = :owner
            """), params)
            current = ProfileResult.model_validate(snapshot)
            updated = apply_change(current, change)
            if updated != current:
                if summarize(current, change.field) != summarize(base, change.field):
                    raise HTTPException(409, "这个画像字段已有新值，请保留当前设置或重新提出修改。")
                write_profile(connection, account.id, updated, f"确认课程对话中的{FIELDS[change.field]}建议")
                connection.execute(text("""
                    UPDATE profile_interviews SET revision = revision + 1, updated_at = now() WHERE id = :interview
                """), {"interview": interview})
            status = "accepted"
        connection.execute(text("UPDATE study_profile_suggestions SET status = :status WHERE id = :id"),
                           {**params, "status": status})
        return render_suggestion(row.id, change, base, status)
