from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime, time, timedelta
from heapq import heappop, heappush
from statistics import median
from typing import Annotated, Literal
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import APIRouter, Depends, HTTPException
from pydantic import Field, StringConstraints
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import database
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.chat_profile import read_course_evidence, sync_chat_profile
from app.profile_demo.course_identity import course_key
from app.profile_demo.models import ProfileResult, Shape
from app.profile_demo.onboarding_store import write_profile
from app.profile_demo.suggestions import ProfileChange, apply_change


router = APIRouter(prefix="/profile-activity", tags=["profile-activity"])
SignedIn = Annotated[Account, Depends(require_account)]
ResourceKind = Literal["handout", "graph", "video", "reading"]
RESOURCE_LABELS: dict[ResourceKind, str] = {
    "handout": "图文讲义", "graph": "知识图谱", "video": "讲解视频", "reading": "拓展阅读",
}


class ActivitySession(Shape):
    id: UUID


class Heartbeat(Shape):
    sequence: int = Field(ge=1, le=1_000_000, strict=True)


class ResourceChoice(Shape):
    kind: ResourceKind


MIN_COMPLETION_SECONDS = 30


class CourseCorrection(Shape):
    subject: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class SkillActivity(Shape):
    skill: str
    attempts: int
    latest_passed: bool


class TopicActivity(Shape):
    topic: str
    studied: bool


class CourseActivity(Shape):
    key: str
    subject: str
    last_active: datetime
    seconds: int
    topics: list[TopicActivity]
    skills: list[SkillActivity]
    latest_bundle_id: UUID | None = None
    repeated_errors: list[str] = Field(default_factory=list)


class ActivityView(Shape):
    courses: list[CourseActivity]
    seconds_7d: int
    seconds_28d: int
    days_28d: int
    usual_minutes: int | None
    choices: dict[ResourceKind, int]
    suggested_resource: ResourceKind | None


@dataclass
class CourseHistory:
    subject: str
    last_active: datetime
    topics: dict[str, bool] = field(default_factory=dict)
    skills: list[SkillActivity] = field(default_factory=list)
    latest_bundle_id: UUID | None = None
    repeated_errors: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class Interval:
    start: datetime
    end: datetime
    activated: datetime
    bundle_id: UUID
    course: str


def distinct_time(intervals: list[Interval]) -> list[tuple[datetime, datetime, Interval]]:
    """Attribute overlapping seconds to the most recently activated learning view."""
    boundaries = sorted({instant for item in intervals for instant in (item.start, item.end)})
    starts = sorted(enumerate(intervals), key=lambda pair: pair[1].start)
    live = []
    segments = []
    position = 0
    for start, end in zip(boundaries, boundaries[1:]):
        while position < len(starts) and starts[position][1].start <= start:
            index, item = starts[position]
            heappush(live, (-item.activated.timestamp(), index, item))
            position += 1
        while live and live[0][2].end <= start:
            heappop(live)
        if live:
            segments.append((start, end, live[0][2]))
    return segments


def zone_for(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name)
    except (ValueError, ZoneInfoNotFoundError) as error:
        raise HTTPException(422, "学习时间需要有效的时区。") from error


def daily_time(segments: list[tuple[datetime, datetime, Interval]], zone: ZoneInfo) -> tuple[dict, int | None]:
    days: dict = defaultdict(float)
    sessions: list[tuple[datetime, float]] = []
    last_end = None
    for start, end, _ in segments:
        length = (end - start).total_seconds()
        if last_end is None or start - last_end > timedelta(minutes=30):
            sessions.append((start, length))
        else:
            origin, seconds = sessions[-1]
            sessions[-1] = (origin, seconds + length)
        last_end = end
        while start < end:
            day = start.astimezone(zone).date()
            midnight = datetime.combine(day + timedelta(days=1), time(), zone).astimezone(UTC)
            boundary = min(end, midnight)
            days[day] += (boundary - start).total_seconds()
            start = boundary
    eligible = [(start, seconds) for start, seconds in sessions if seconds >= 180]
    usual = None
    if len(eligible) >= 5 and len({start.astimezone(zone).date() for start, _ in eligible}) >= 3:
        usual = round(median(seconds for _, seconds in eligible) / 60)
    return days, usual


def resource_preferences(connection: Connection, user_id: UUID, cutoff: datetime,
                         zone: ZoneInfo) -> tuple[dict[ResourceKind, int], ResourceKind | None]:
    choices = connection.execute(text("""
        SELECT c.resource_type, c.created_at, j.task_id FROM study_resource_choices c
        JOIN generation_jobs j ON j.id = c.bundle_id AND j.user_id = c.user_id
        WHERE c.user_id = :owner AND c.created_at >= :cutoff
        ORDER BY c.created_at, c.bundle_id
    """), {"owner": user_id, "cutoff": cutoff})
    counts: Counter[ResourceKind] = Counter()
    in_session: set[UUID] = set()
    tasks: set[UUID] = set()
    dates = set()
    last = None
    for choice in choices:
        if last is None or choice.created_at - last > timedelta(minutes=30):
            in_session.clear()
        last = choice.created_at
        if choice.task_id in in_session:
            continue
        in_session.add(choice.task_id)
        tasks.add(choice.task_id)
        dates.add(last.astimezone(zone).date())
        counts[choice.resource_type] += 1
    total = counts.total()
    recommendation = None
    if total >= 5 and len(tasks) >= 3 and len(dates) >= 3:
        order = sorted(RESOURCE_LABELS, key=lambda kind: counts[kind], reverse=True)
        first, second = order[:2]
        if counts[first] * 5 >= total * 3 and (counts[first] - counts[second]) * 5 >= total:
            recommendation = first
    return dict(counts), recommendation


def activity_view(connection: Connection, user_id: UUID, zone: ZoneInfo) -> ActivityView:
    now = datetime.now(UTC)
    today = now.astimezone(zone).date()
    cutoff = datetime.combine(today - timedelta(days=27), time(), zone).astimezone(UTC)
    rows = connection.execute(text("""
        SELECT s.bundle_id, s.started_at AS activated, greatest(i.started_at, :cutoff) AS started_at,
               i.ended_at, coalesce(c.subject, j.task_snapshot -> 'course_resource_plan' ->> 'course') AS course
        FROM study_activity_intervals i
        JOIN study_activity_sessions s ON s.id = i.session_id
        JOIN generation_jobs j ON j.id = s.bundle_id AND j.user_id = s.user_id
        LEFT JOIN LATERAL (
            SELECT subject FROM study_course_corrections WHERE bundle_id = j.id AND user_id = j.user_id
            ORDER BY id DESC LIMIT 1
        ) c ON true
        WHERE s.user_id = :owner AND i.ended_at > :cutoff
    """), {"owner": user_id, "cutoff": cutoff}).all()
    segments = distinct_time([Interval(row.started_at, row.ended_at, row.activated, row.bundle_id, course_key(row.course))
                              for row in rows])
    days, usual = daily_time(segments, zone)
    course_seconds: dict[str, float] = defaultdict(float)
    bundle_seconds: dict[UUID, float] = defaultdict(float)
    recent: dict[str, datetime] = {}
    for start, end, interval in segments:
        duration = (end - start).total_seconds()
        course_seconds[interval.course] += duration
        bundle_seconds[interval.bundle_id] += duration
        recent[interval.course] = end

    courses: dict[str, CourseHistory] = {}
    finished = set(connection.execute(text("""
        SELECT DISTINCT bundle_id FROM study_resource_completions WHERE user_id = :owner
    """), {"owner": user_id}).scalars())
    for event in read_course_evidence(connection, user_id):
        key = course_key(event.subject)
        course = courses.setdefault(key, CourseHistory(event.subject, event.occurred_at))
        if course.latest_bundle_id is None:
            course.latest_bundle_id = event.bundle_id
        if event.topic:
            course.topics[event.topic] = (course.topics.get(event.topic, False) or event.bundle_id in finished
                                          or bundle_seconds.get(event.bundle_id, 0) >= 30
                                          or event.observation.mastery is not None)

    attempts = connection.execute(text("""
        SELECT skill_key, count(*) AS attempts, max(evaluated_at) AS last_active,
               (array_agg(score = maximum_score ORDER BY evaluated_at DESC, id))[1] AS latest_passed
        FROM learning_attempts
        WHERE user_id = :owner AND assessment_axis IS NOT NULL AND first_independent_attempt
          AND evaluated_at BETWEEN :since AND :now AND strpos(skill_key, '·') > 0
        GROUP BY skill_key
        ORDER BY max(evaluated_at) DESC
    """), {"owner": user_id, "since": now - timedelta(days=30), "now": now})
    for row in attempts:
        subject, skill = row.skill_key.split("·", 1)
        course = courses.setdefault(course_key(subject), CourseHistory(subject, row.last_active))
        course.last_active = max(course.last_active, row.last_active)
        course.skills.append(SkillActivity(skill=skill, attempts=row.attempts, latest_passed=row.latest_passed))
    errors = connection.execute(text("""
        SELECT skill_key, tag FROM learning_attempts a
        CROSS JOIN LATERAL jsonb_array_elements_text(a.error_tags) AS tags(tag)
        WHERE user_id = :owner AND assessment_axis IS NOT NULL AND first_independent_attempt
          AND evaluated_at BETWEEN :since AND :now AND strpos(skill_key, '·') > 0
        GROUP BY skill_key, tag HAVING count(DISTINCT a.request_id) >= 2
        ORDER BY skill_key, tag
    """), {"owner": user_id, "since": now - timedelta(days=30), "now": now})
    for row in errors:
        subject, _ = row.skill_key.split("·", 1)
        if (course := courses.get(course_key(subject))) is not None:
            course.repeated_errors.append(row.tag)
    result = sorted((
        CourseActivity(key=key, subject=course.subject, last_active=max(course.last_active, recent.get(key, course.last_active)),
                       seconds=int(course_seconds[key]), skills=course.skills, latest_bundle_id=course.latest_bundle_id,
                       repeated_errors=course.repeated_errors,
                       topics=[TopicActivity(topic=topic, studied=studied) for topic, studied in list(course.topics.items())[:8]])
        for key, course in courses.items()
    ), key=lambda course: course.last_active, reverse=True)
    choices, preferred = resource_preferences(connection, user_id, cutoff, zone)
    return ActivityView(courses=result, seconds_7d=int(sum(seconds for day, seconds in days.items()
                                                           if day >= today - timedelta(days=6))),
                        seconds_28d=int(sum(days.values())), days_28d=len(days), usual_minutes=usual,
                        choices=choices, suggested_resource=preferred)


@router.get("")
def activity(account: SignedIn, timezone: Annotated[str, Field(max_length=80)] = "UTC") -> ActivityView:
    zone = zone_for(timezone)
    with database.get_engine().connect() as connection:
        return activity_view(connection, account.id, zone)


@router.post("/choices/{bundle_id}", status_code=204)
def choose_resource(bundle_id: UUID, data: ResourceChoice, account: SignedIn) -> None:
    with database.get_engine().begin() as connection:
        connection.execute(text("""
            INSERT INTO study_resource_choices (bundle_id, user_id, resource_type)
            SELECT j.id, j.user_id, :kind FROM generation_jobs j
            WHERE j.id = :bundle AND j.user_id = :owner AND j.task_snapshot ? 'course_resource_plan'
              AND EXISTS (SELECT 1 FROM generation_job_items
                          WHERE job_id = j.id AND resource_type = :kind AND status = 'succeeded')
              AND (SELECT count(*) FROM generation_job_items
                   WHERE job_id = j.id AND status = 'succeeded') >= 2
            ON CONFLICT (bundle_id) DO NOTHING
        """), {"bundle": bundle_id, "owner": account.id, "kind": data.kind})


@router.put("/courses/{bundle_id}")
def correct_course(bundle_id: UUID, data: CourseCorrection, account: SignedIn,
                   timezone: Annotated[str, Field(max_length=80)] = "UTC") -> ActivityView:
    zone = zone_for(timezone)
    with database.get_engine().begin() as connection:
        affected = connection.execute(text("""
            INSERT INTO study_course_corrections (bundle_id, user_id, subject)
            SELECT id, user_id, :subject FROM generation_jobs
            WHERE id = :bundle AND user_id = :owner AND task_snapshot ? 'course_resource_plan'
        """), {"bundle": bundle_id, "owner": account.id, "subject": data.subject})
        if affected.rowcount != 1:
            raise HTTPException(404, "未找到要更正的课程记录。")
        sync_chat_profile(connection, account.id)
        return activity_view(connection, account.id, zone)


@router.post("/preferred-resource", status_code=204)
def confirm_resource(data: ResourceChoice, account: SignedIn,
                     timezone: Annotated[str, Field(max_length=80)] = "UTC") -> None:
    zone = zone_for(timezone)
    cutoff = datetime.combine(datetime.now(zone).date() - timedelta(days=27), time(), zone).astimezone(UTC)
    params = {"owner": account.id}
    with database.get_engine().begin() as connection:
        interview = connection.scalar(text("""
            SELECT id FROM profile_interviews WHERE user_id = :owner AND status = 'completed'
            ORDER BY created_at DESC, id DESC LIMIT 1 FOR UPDATE
        """), params)
        if interview is None:
            raise HTTPException(409, "请先完成建档。")
        _, suggested = resource_preferences(connection, account.id, cutoff, zone)
        if suggested != data.kind:
            raise HTTPException(409, "近期资源选择已有变化，请刷新后查看。")
        snapshot = connection.scalar(text("""
            SELECT p.snapshot FROM learner_profiles l
            JOIN profile_versions p ON p.user_id = l.user_id AND p.version = l.current_version
            WHERE l.user_id = :owner
        """), params)
        current = ProfileResult.model_validate(snapshot)
        updated = apply_change(current, ProfileChange(field="resource", value=RESOURCE_LABELS[data.kind], quote=""))
        if updated != current:
            write_profile(connection, account.id, updated, "确认近期资源选择建议")
            connection.execute(text("""
                UPDATE profile_interviews SET revision = revision + 1, updated_at = now() WHERE id = :id
            """), {"id": interview})


@router.post("/sessions/{bundle_id}", status_code=201)
def begin_session(bundle_id: UUID, account: SignedIn, resource: ResourceChoice | None = None) -> ActivitySession:
    with database.get_engine().begin() as connection:
        session = connection.scalar(text("""
            INSERT INTO study_activity_sessions (bundle_id, user_id, resource_type)
            SELECT j.id, j.user_id, :kind FROM generation_jobs j
            WHERE j.id = :bundle AND j.user_id = :owner AND j.task_snapshot ? 'course_resource_plan'
              AND (CAST(:kind AS text) IS NULL OR EXISTS (
                  SELECT 1 FROM generation_job_items WHERE job_id = j.id AND resource_type = :kind AND status = 'succeeded'
              ))
            RETURNING id
        """), {"bundle": bundle_id, "owner": account.id, "kind": resource.kind if resource else None})
    if session is None:
        raise HTTPException(404, "未找到这组学习资源。")
    return ActivitySession(id=session)


@router.post("/completions/{bundle_id}", status_code=204)
def complete_resource(bundle_id: UUID, resource: ResourceChoice, account: SignedIn) -> None:
    with database.get_engine().begin() as connection:
        params = {"bundle": bundle_id, "owner": account.id, "kind": resource.kind}
        available = connection.scalar(text("""
            SELECT 1 FROM generation_job_items i JOIN generation_jobs j ON j.id = i.job_id
            WHERE i.job_id = :bundle AND i.user_id = :owner AND i.resource_type = :kind AND i.status = 'succeeded'
              AND j.task_snapshot ? 'course_resource_plan'
        """), params)
        if available is None:
            raise HTTPException(404, "未找到可学习的资源。")
        if connection.scalar(text("""
            SELECT 1 FROM study_resource_completions
            WHERE bundle_id = :bundle AND user_id = :owner AND resource_type = :kind
        """), params):
            return
        elapsed = connection.scalar(text("""
            SELECT coalesce(sum(extract(epoch FROM upper(period) - lower(period))), 0)
            FROM unnest((
                SELECT range_agg(tstzrange(i.started_at, i.ended_at))
                FROM study_activity_intervals i JOIN study_activity_sessions s ON s.id = i.session_id
                WHERE s.bundle_id = :bundle AND s.user_id = :owner AND s.resource_type = :kind
            )) AS covered(period)
        """), params)
        if elapsed < MIN_COMPLETION_SECONDS:
            raise HTTPException(409, "请继续学习这份资料，累计至少 30 秒有效查看后可标记完成。")
        inserted = connection.scalar(text("""
            INSERT INTO study_resource_completions (bundle_id, user_id, resource_type)
            VALUES (:bundle, :owner, :kind) ON CONFLICT (bundle_id, resource_type) DO NOTHING RETURNING true
        """), params)
        if inserted:
            sync_chat_profile(connection, account.id)


@router.post("/sessions/{session_id}/heartbeat", status_code=204)
def heartbeat(session_id: UUID, data: Heartbeat, account: SignedIn) -> None:
    with database.get_engine().begin() as connection:
        session = connection.execute(text("""
            SELECT last_seen_at, last_sequence FROM study_activity_sessions
            WHERE id = :id AND user_id = :owner FOR UPDATE
        """), {"id": session_id, "owner": account.id}).one_or_none()
        if session is None:
            raise HTTPException(404, "学习计时会话已结束。")
        if data.sequence <= session.last_sequence:
            return
        ended = connection.scalar(text("SELECT clock_timestamp()"))
        elapsed = ended - session.last_seen_at
        params = {"id": session_id, "seq": data.sequence, "ended": ended}
        if data.sequence == session.last_sequence + 1 and timedelta() < elapsed <= timedelta(seconds=20):
            connection.execute(text("""
                INSERT INTO study_activity_intervals (session_id, sequence, started_at, ended_at)
                VALUES (:id, :seq, :started, :ended)
            """), {**params, "started": max(session.last_seen_at, ended - timedelta(seconds=15))})
        connection.execute(text("""
            UPDATE study_activity_sessions SET last_sequence = :seq, last_seen_at = :ended WHERE id = :id
        """), params)
