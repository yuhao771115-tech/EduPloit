import re
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Annotated, Literal
from unicodedata import normalize
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Response
from sqlalchemy import text

from app import database
from app.profile_demo.accounts import Account, require_account
from app.profile_demo.activity import ActivityView, activity_view
from app.profile_demo.course_identity import course_key
from app.profile_demo.models import Profile, SelfReportedLevel, Shape


router = APIRouter(prefix="/api/profile-demo/resource-recommendations", tags=["resource-recommendations"])
SignedIn = Annotated[Account, Depends(require_account)]
ResourceKind = Literal["video", "reading", "interactive", "exercise"]
FORMAT_TERMS: dict[ResourceKind, tuple[str, ...]] = {
    "video": ("视频", "微课", "动画"),
    "reading": ("讲义", "教材", "笔记", "阅读", "文档", "文字"),
    "interactive": ("交互", "可视化", "模拟", "演示"),
    "exercise": ("练习", "刷题", "题单", "实操", "测验"),
}


class Resource(Shape):
    slug: str
    course: str
    kind: ResourceKind
    title: str
    description: str
    provider: str
    url: str
    cover_url: str | None
    duration_seconds: int
    level: Literal["基础", "应用"]
    topics: list[str]


class Recommendation(Resource):
    reason: str | None = None


class RecommendationFeed(Shape):
    personalized: bool
    resources: list[Recommendation]


@dataclass
class CourseSignals:
    weak: list[str] = field(default_factory=list)
    next_topic: str | None = None
    recent_topics: list[str] = field(default_factory=list)
    has_goal: bool = False
    has_background: bool = False
    recently_active: bool = False
    level: SelfReportedLevel | None = None


def folded(value: str) -> str:
    return normalize("NFKC", value).casefold()


def mentions(label: str, value: str) -> bool:
    term, phrase = folded(label), folded(value)
    if term.isascii() and re.fullmatch(r"[a-z0-9]+", term):
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", phrase))
    return len(term) >= 2 and "".join(term.split()) in "".join(phrase.split())


def matching_topic(resource: Resource, topics: list[str]) -> str | None:
    return next((topic for topic in topics if any(mentions(tag, topic) for tag in resource.topics)), None)


def learning_signals(resources: list[Resource], profile: Profile, activity: ActivityView) -> dict[str, CourseSignals]:
    courses = {course_key(item.course): item.course for item in resources}
    result = {key: CourseSignals() for key in courses}
    cutoff = datetime.now(UTC) - timedelta(days=30)
    goals = [*profile.learning_goals.current_courses, *profile.learning_goals.selected,
             *(goal.label for goal in profile.learning_goals.recent)]
    if profile.learning_goals.priority:
        goals.append(profile.learning_goals.priority)
    for key, name in courses.items():
        result[key].has_goal = any(course_key(goal) == key or mentions(name, goal) or mentions(key, goal) for goal in goals)
    for subject in profile.knowledge_base:
        if (signal := result.get(course_key(subject.subject))) is None:
            continue
        signal.has_background = True
        signal.level = subject.self_reported_level
        signal.next_topic = subject.next_topic
        signal.weak.extend(item.topic for item in subject.topic_assessments
                           if item.status == "needs_review" and item.assessed_at >= cutoff)
        if subject.last_topic and subject.last_learning_at and subject.last_learning_at >= cutoff:
            signal.recent_topics.append(subject.last_topic)
    for gap in profile.learning_difficulties.course_gaps:
        if gap.topic and (signal := result.get(course_key(gap.subject))) is not None:
            signal.weak.append(gap.topic)
    for course in activity.courses:
        if (signal := result.get(course.key)) is None or course.last_active < cutoff:
            continue
        signal.recently_active = True
        signal.weak.extend(skill.skill for skill in course.skills if not skill.latest_passed)
        signal.weak.extend(course.repeated_errors)
        signal.recent_topics.extend(topic.topic for topic in course.topics[:3] if not topic.studied)
    return result


def rank_resources(resources: list[Resource], profile: Profile, activity: ActivityView) -> RecommendationFeed:
    by_course = learning_signals(resources, profile, activity)
    preferences = profile.resource_preferences
    first_choice = preferences.first_choice or ""
    session_minutes = profile.learning_time.minutes if profile.learning_time.period in {"每次", "每天"} else None
    ranked = []
    for resource in resources:
        signal = by_course[course_key(resource.course)]
        weak = matching_topic(resource, signal.weak)
        next_topic = matching_topic(resource, [signal.next_topic] if signal.next_topic else [])
        recent = matching_topic(resource, signal.recent_topics)
        terms = FORMAT_TERMS[resource.kind]
        score = 0
        reason: str | None = None
        if weak:
            score, reason = 100, f"适合复习「{weak}」"
        elif next_topic:
            score, reason = 85, f"衔接下一步「{next_topic}」"
        elif recent:
            score, reason = 65, f"延续近期学习的「{recent}」"
        elif signal.has_goal:
            score, reason = 40, f"匹配你的《{resource.course}》学习目标"
        elif signal.recently_active:
            score, reason = 30, f"你近期在学习《{resource.course}》"
        elif signal.has_background:
            score, reason = 20, f"与你画像中的《{resource.course}》相关"
        if any(term in first_choice for term in terms):
            score += 8
            reason = reason or "匹配你优先选择的资源形式"
        elif any(term in preference for term in terms for preference in preferences.formats):
            score += 4
            reason = reason or "匹配你偏好的资源形式"
        elif resource.kind == "video" and activity.suggested_resource == "video":
            score += 3
            reason = reason or "你近期经常选择讲解视频"
        if (signal.level in {"entry", "basic"} and resource.level == "基础"
                or signal.level in {"proficient", "advanced"} and resource.level == "应用"):
            score += 3
        if session_minutes and resource.duration_seconds <= session_minutes * 60:
            score += 2
        ranked.append((score, Recommendation(**resource.model_dump(), reason=reason)))
    ranked.sort(key=lambda item: item[0], reverse=True)
    items = [item for _, item in ranked]
    return RecommendationFeed(personalized=any(item.reason for item in items), resources=items)


@router.get("")
def recommendations(account: SignedIn, response: Response) -> RecommendationFeed:
    response.headers["Cache-Control"] = "private, no-store"
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT slug, course, kind, title, description, provider, url, cover_url, duration_seconds, level, topics
            FROM recommended_learning_resources
            ORDER BY position, slug
        """)).mappings()
        resources = [Resource.model_validate(row) for row in rows]
        snapshot = connection.scalar(text("""
            SELECT version.snapshot
            FROM learner_profiles profile
            JOIN profile_versions version ON version.user_id = profile.user_id AND version.version = profile.current_version
            WHERE profile.user_id = :owner
        """), {"owner": account.id})
        profile = Profile.model_validate({name: snapshot[name] for name in Profile.model_fields if name in snapshot}) if snapshot else Profile()
        activity = activity_view(connection, account.id, ZoneInfo("UTC"))
    return rank_resources(resources, profile, activity)
