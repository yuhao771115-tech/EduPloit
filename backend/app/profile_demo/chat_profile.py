from collections import defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
import re
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.engine import Connection

from app.profile_demo.chat_evidence import ChatObservation, DifficultyObservation, validate_observation
from app.profile_demo.course_identity import course_key
from app.profile_demo.goal_evidence import ALIASES, canonical_target, eligible_goal, goal_label, goal_target_key, known_goal_drafts
from app.profile_demo.models import CourseMastery, CurrentDifficulty, LearningGoals, RecentGoal, SubjectKnowledge, TopicAssessment
from app.profile_demo.onboarding_store import lock_current_profile, write_profile_revision


@dataclass(frozen=True)
class CourseEvidence:
    subject: str
    topic: str | None
    message_id: UUID
    occurred_at: datetime
    observation: ChatObservation
    bundle_id: UUID | None
    message: str


def accepted_observation(raw: dict | None) -> ChatObservation:
    return ChatObservation.model_validate({
        key: value for key, value in (raw or {}).items() if key in ChatObservation.model_fields
    })


def read_course_evidence(connection: Connection, user_id: UUID) -> Iterable[CourseEvidence]:
    rows = connection.execute(text("""
        WITH courses AS (
            SELECT CASE WHEN j.id IS NOT NULL THEN
                coalesce(c.subject, j.task_snapshot -> 'course_resource_plan' ->> 'course')
                ELSE m.profile_observation -> 'course' ->> 'subject' END AS subject,
                CASE WHEN j.id IS NOT NULL THEN
                    CASE WHEN j.task_snapshot -> 'course_resource_plan' ->> 'scope' = 'topic'
                         THEN j.task_snapshot -> 'course_resource_plan' ->> 'topic' END
                    ELSE m.profile_observation -> 'course' ->> 'topic' END AS topic,
                m.id, m.created_at, m.profile_observation, m.content, j.id AS bundle_id, m.sequence_no
            FROM learning_conversations t
            JOIN learning_messages m ON m.conversation_id = t.id AND m.role = 'user'
            LEFT JOIN generation_jobs j ON t.kind = 'study' AND j.user_id = t.user_id
                AND j.idempotency_key = concat('study:', t.id, ':', m.request_id)
                AND j.task_snapshot ? 'course_resource_plan'
            LEFT JOIN LATERAL (
                SELECT subject FROM study_course_corrections WHERE bundle_id = j.id AND user_id = j.user_id
                ORDER BY id DESC LIMIT 1
            ) c ON true
            WHERE t.user_id = :owner AND (m.profile_observation IS NOT NULL OR j.id IS NOT NULL
                OR (t.kind IN ('study', 'custom', 'tutor', 'english') AND EXISTS (
                    SELECT 1 FROM learning_messages a WHERE a.conversation_id = t.id AND a.request_id = m.request_id
                        AND a.role = 'assistant'
                ) AND m.content ~* '(数据结构|数据库|计算机组成|计组|操作系统|计算机网络|datastructures|databasesystems|computerorganization)'))
        )
        SELECT * FROM courses ORDER BY created_at DESC, sequence_no DESC
    """), {"owner": user_id})
    for row in rows:
        observation = accepted_observation(row.profile_observation)
        subject = row.subject
        if not subject and row.profile_observation is None:
            fallback = validate_observation(None, row.content).course
            subject = fallback.subject if fallback else None
        if subject:
            yield CourseEvidence(subject, row.topic, row.id, row.created_at, observation, row.bundle_id, row.content)


def normalize_topic(value: str) -> str:
    return "".join(value.casefold().split())


def current_challenges(connection: Connection, user_id: UUID) -> list[CurrentDifficulty]:
    rows = connection.execute(text("""
        SELECT m.id, m.created_at, m.profile_observation
        FROM learning_messages m JOIN learning_conversations t ON m.conversation_id = t.id
        WHERE t.user_id = :owner AND m.role = 'user'
          AND jsonb_array_length(coalesce(m.profile_observation -> 'difficulties', '[]'::jsonb)) > 0
        ORDER BY m.created_at DESC, m.sequence_no DESC
    """), {"owner": user_id})
    current: dict[str, CurrentDifficulty] = {}
    for row in rows:
        items: list[DifficultyObservation] = accepted_observation(row.profile_observation).difficulties
        for item in items:
            if item.kind != "difficulty" or known_goal_drafts(item.quote):
                continue
            key = re.sub(r"[\s，。！？、；,.!?]", "", item.label.casefold())
            if key and key not in current:
                current[key] = CurrentDifficulty(key=key, label=item.label, kind=item.kind, quote=item.quote,
                                                 message_id=row.id, updated_at=row.created_at)
            if len(current) == 5:
                return list(current.values())
    return list(current.values())


def read_recent_goals(connection: Connection, user_id: UUID) -> list[RecentGoal]:
    rows = connection.execute(text("""
        SELECT m.id, m.created_at, m.profile_observation, m.content
        FROM learning_messages m JOIN learning_conversations t ON m.conversation_id = t.id
        WHERE t.user_id = :owner AND m.role = 'user' AND (
            m.profile_observation ? 'goals' OR (NOT coalesce(m.profile_observation ? 'goals', false) AND m.content ~* :known
                AND EXISTS (SELECT 1 FROM learning_messages a WHERE a.conversation_id = t.id
                    AND a.request_id = m.request_id AND a.role = 'assistant'))
        )
        ORDER BY m.created_at DESC, m.sequence_no DESC
    """), {"owner": user_id, "known": "|".join(re.escape(alias) for aliases in ALIASES.values() for alias in aliases)})
    goals: dict[str, RecentGoal] = {}
    for row in rows:
        # Historical messages predate the reviewer. Only import explicit, rule-checked targets.
        drafts = (accepted_observation(row.profile_observation).goals
                  if "goals" in (row.profile_observation or {}) else known_goal_drafts(row.content))
        for item in drafts:
            if ("goals" in (row.profile_observation or {}) and not item.reviewed) or not eligible_goal(item, row.content):
                continue
            key = goal_target_key(canonical_target(item.target))
            if key not in goals:
                goals[key] = RecentGoal(key=key, label=goal_label(item), quote=item.quote,
                                        message_id=row.id, updated_at=row.created_at)
            if len(goals) == 5:
                return list(goals.values())
    return list(goals.values())


def merge_recent_goals(goals: LearningGoals, recent: list[RecentGoal]) -> LearningGoals:
    seen = {key for goal in recent for key in (goal.key, goal_target_key(goal.label))}
    remaining = 5 - len(recent)
    selected = []
    courses = []
    other = None
    legacy = [(name, "course") for name in goals.current_courses]
    legacy.extend((name, "selected") for name in goals.selected)
    if goals.other:
        legacy.append((goals.other, "other"))
    legacy.sort(key=lambda item: item[0] != goals.priority)
    for name, kind in legacy:
        key = goal_target_key(canonical_target(name))
        if key in seen or not remaining:
            continue
        seen.add(key)
        remaining -= 1
        if kind == "course":
            courses.append(name)
        elif kind == "selected":
            selected.append(name)
        else:
            other = name
    return LearningGoals(recent=recent, selected=selected, current_courses=courses, other=other,
                         priority=goals.priority if goals.priority in [*courses, *selected] else None)


def course_mastery(rounds: int, completions: int, topics: list[TopicAssessment]) -> CourseMastery | None:
    demonstrated = sum(item.status in {"basic", "applied"} for item in topics)
    if demonstrated >= 2:
        return CourseMastery(level="basic", basis="demonstrated", rounds=rounds,
                             completed_resources=completions, demonstrated_topics=demonstrated)
    if rounds >= 3 and completions >= 1 and not any(item.status == "needs_review" for item in topics):
        return CourseMastery(level="basic", basis="learning_activity", rounds=rounds,
                             completed_resources=completions, demonstrated_topics=demonstrated)
    if rounds >= 2 or completions or demonstrated:
        return CourseMastery(level="entry", basis="learning_activity", rounds=rounds,
                             completed_resources=completions, demonstrated_topics=demonstrated)
    return None


def sync_chat_profile(connection: Connection, user_id: UUID) -> bool:
    saved = lock_current_profile(connection, user_id)
    if saved is None:
        return False
    interview, current = saved
    courses: dict[str, SubjectKnowledge] = {}
    assessed: dict[str, dict[str, TopicAssessment]] = {}
    rounds: dict[str, set[str]] = defaultdict(set)
    completed: dict[str, int] = defaultdict(int)
    resources = dict(connection.execute(text("""
        SELECT bundle_id, count(*) FROM study_resource_completions WHERE user_id = :owner GROUP BY bundle_id
    """), {"owner": user_id}).tuples().all())
    for event in read_course_evidence(connection, user_id):
        key = course_key(event.subject)
        rounds[key].add(normalize_topic(event.message.rstrip("。！？!? ")))
        completed[key] += resources.get(event.bundle_id, 0)
        if key not in courses:
            display_name = key if event.subject in {"计组", "计算机组成"} else event.subject
            courses[key] = SubjectKnowledge(
                subject=display_name, course_key=key, source="activity",
                last_learning_at=event.occurred_at, last_topic=event.topic,
            )
        if event.topic is not None and courses[key].last_topic is None:
            courses[key].last_topic = event.topic
        result = event.observation.mastery
        if result is not None:
            assessed.setdefault(key, {}).setdefault(normalize_topic(result.topic), TopicAssessment(
                topic=result.topic, status=result.status, reason=result.reason, quote=result.quote,
                message_id=event.message_id, assessed_at=event.occurred_at,
            ))
    attempts = connection.execute(text("""
        SELECT skill_key, max(evaluated_at) AS last_learning_at
        FROM learning_attempts WHERE user_id = :owner AND assessment_axis IS NOT NULL
          AND first_independent_attempt AND strpos(skill_key, '·') > 0
        GROUP BY skill_key ORDER BY max(evaluated_at) DESC, skill_key
    """), {"owner": user_id})
    for attempt in attempts:
        subject, topic = attempt.skill_key.split("·", 1)
        key = course_key(subject)
        recorded = courses.get(key)
        if recorded is None:
            courses[key] = SubjectKnowledge(subject=subject, course_key=key, source="activity",
                                            last_learning_at=attempt.last_learning_at, last_topic=topic)
        elif recorded.last_learning_at is None or attempt.last_learning_at > recorded.last_learning_at:
            recorded.last_learning_at = attempt.last_learning_at
            recorded.last_topic = topic
    training = connection.execute(text("""
        WITH ranked AS (
            SELECT id, skill_key, evaluated_at, score = maximum_score AS passed, answer_payload,
                   row_number() OVER (PARTITION BY skill_key ORDER BY evaluated_at DESC, id DESC) AS rank
            FROM learning_attempts
            WHERE user_id = :owner AND rubric_version = 'course-practice-v1' AND first_independent_attempt
              AND evaluated_at BETWEEN now() - interval '30 days' AND now()
        )
        SELECT * FROM ranked WHERE rank <= 2 ORDER BY skill_key, rank
    """), {"owner": user_id})
    scored = defaultdict(list)
    for row in training:
        scored[row.skill_key].append(row)
    for skill, samples in scored.items():
        subject, topic = skill.split("·", 1)
        latest = samples[0]
        if not latest.passed:
            status, reason = "needs_review", "最近一次独立作答有误，建议完成对应知识点的变式练习。"
        elif len(samples) == 2 and all(sample.passed for sample in samples):
            applied = any(sample.answer_payload["difficulty"] == "应用" for sample in samples)
            status = "applied" if applied else "basic"
            reason = "已连续独立答对两个不同题族的题目。"
        else:
            continue
        assessed.setdefault(course_key(subject), {})[normalize_topic(topic)] = TopicAssessment(
            topic=topic, status=status, reason=reason, quote=latest.answer_payload["answer"],
            attempt_id=latest.id, assessed_at=latest.evaluated_at,
        )
    for learner_course in current.knowledge_base:
        if learner_course.source == "self_reported":
            key = course_key(learner_course.subject)
            activity = courses.get(key)
            courses[key] = learner_course.model_copy(update={
                "course_key": key if activity else learner_course.course_key,
                "last_learning_at": activity.last_learning_at if activity else None,
                "last_topic": activity.last_topic if activity else None,
            })
    knowledge = []
    for key, course in sorted(courses.items(), key=lambda entry: (
        entry[1].last_learning_at.timestamp() if entry[1].last_learning_at else float("-inf")
    ), reverse=True):
        topics = list(assessed.get(key, {}).values())
        knowledge.append(course.model_copy(update={
            "topic_assessments": topics, "mastery": course_mastery(len(rounds[key]), completed[key], topics),
        }))
    difficulties = current.learning_difficulties.model_copy(update={"current": current_challenges(connection, user_id)})
    goals = merge_recent_goals(current.learning_goals, read_recent_goals(connection, user_id))
    updated = current.model_copy(update={
        "knowledge_base": knowledge, "learning_difficulties": difficulties, "learning_goals": goals,
    })
    updated = type(current).model_validate(updated.model_dump())
    if current == updated:
        return False
    write_profile_revision(connection, user_id, interview, updated, "根据课程活动及对话更新学习画像")
    return True
