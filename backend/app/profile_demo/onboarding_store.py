from dataclasses import dataclass
from json import dumps
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import database
from app.profile_demo.models import INTERVIEW_DIMENSIONS, InterviewView, ProfileResult, Question, Turn


@dataclass(frozen=True)
class SavedInterview:
    view: InterviewView
    revision: int


def read_interview(connection: Connection, user_id: UUID, session_id: UUID | None = None) -> SavedInterview | None:
    row = connection.execute(text("""
        SELECT i.id, i.revision, i.active_question, p.snapshot,
               coalesce(answers.history, '[]'::jsonb) AS history
        FROM profile_interviews i
        LEFT JOIN learner_profiles l ON i.status = 'completed' AND l.user_id = i.user_id
        LEFT JOIN profile_versions p ON p.user_id = l.user_id AND p.version = l.current_version
        LEFT JOIN LATERAL (
            SELECT jsonb_agg(jsonb_build_object(
                'question', a.question_snapshot, 'selected', a.selected_options,
                'text', coalesce(a.raw_text, ''), 'skipped', a.status = 'skipped'
            ) ORDER BY a.turn_number) AS history
            FROM profile_answers a
            WHERE a.interview_id = i.id AND a.question_snapshot IS NOT NULL
        ) answers ON true
        WHERE i.user_id = :user_id AND i.status IN ('active', 'completed')
            AND i.id = coalesce(:session_id, i.id)
        ORDER BY i.created_at DESC, i.id DESC LIMIT 1
    """), {"user_id": user_id, "session_id": session_id}).one_or_none()
    if row is None:
        return None
    return SavedInterview(InterviewView.model_validate({
        "id": row.id,
        "question": row.active_question,
        "history": row.history,
        "max_turns": len(INTERVIEW_DIMENSIONS),
        "profile": row.snapshot,
    }), row.revision)


def get_onboarding(user_id: UUID, session_id: UUID | None = None) -> SavedInterview | None:
    with database.get_engine().connect() as connection:
        return read_interview(connection, user_id, session_id)


def start_onboarding(user_id: UUID, question: Question) -> InterviewView:
    with database.get_engine().begin() as connection:
        connection.execute(text("SELECT id FROM users WHERE id = :user_id FOR UPDATE"), {"user_id": user_id})
        existing = read_interview(connection, user_id)
        if existing:
            return existing.view

        session_id = connection.scalar(text("""
            INSERT INTO profile_interviews (id, user_id, questionnaire_version_id, active_question_key, active_question)
            SELECT :id, :user_id, id, :dimension, CAST(:question AS jsonb)
            FROM questionnaire_versions WHERE status = 'published'
            RETURNING id
        """), {"id": uuid4(), "user_id": user_id, "dimension": question.dimension, "question": question.model_dump_json()})
        if session_id is None:
            raise HTTPException(503, "建档题库尚未就绪，请稍后再试。")
        return InterviewView(id=session_id, question=question, history=[], max_turns=len(INTERVIEW_DIMENSIONS), profile=None)


def write_profile(connection: Connection, user_id: UUID, profile: ProfileResult, reason: str) -> None:
    version = connection.scalar(text("""
        INSERT INTO learner_profiles (user_id, current_version)
        VALUES (:user_id, 1)
        ON CONFLICT (user_id) DO UPDATE
            SET current_version = learner_profiles.current_version + 1, updated_at = now()
        RETURNING current_version
    """), {"user_id": user_id})
    connection.execute(text("""
        INSERT INTO profile_versions (user_id, version, snapshot, change_summary)
        VALUES (:user_id, :version, CAST(:snapshot AS jsonb), :reason)
    """), {"user_id": user_id, "version": version, "snapshot": profile.model_dump_json(), "reason": reason})


def lock_current_profile(connection: Connection, user_id: UUID) -> tuple[UUID, ProfileResult] | None:
    interview = connection.scalar(text("""
        SELECT id FROM profile_interviews WHERE user_id = :owner AND status = 'completed'
        ORDER BY created_at DESC, id DESC LIMIT 1 FOR UPDATE
    """), {"owner": user_id})
    if interview is None:
        return None
    snapshot = connection.scalar(text("""
        SELECT p.snapshot FROM learner_profiles l
        JOIN profile_versions p ON p.user_id = l.user_id AND p.version = l.current_version
        WHERE l.user_id = :owner
    """), {"owner": user_id})
    return (interview, ProfileResult.model_validate(snapshot)) if snapshot is not None else None


def write_profile_revision(connection: Connection, user_id: UUID, interview: UUID,
                           updated: ProfileResult, reason: str) -> None:
    write_profile(connection, user_id, updated, reason)
    connection.execute(text("""
        UPDATE profile_interviews SET revision = revision + 1, updated_at = now() WHERE id = :id
    """), {"id": interview})


def save_onboarding(
    user_id: UUID,
    saved: SavedInterview,
    *,
    question: Question | None = None,
    turn: Turn | None = None,
    profile: ProfileResult | None = None,
    reason: str = "完成初始建档",
) -> InterviewView:
    view = saved.view
    with database.get_engine().begin() as connection:
        changed = connection.scalar(text("""
            UPDATE profile_interviews
            SET revision = revision + 1, updated_at = now(), status = :status,
                active_question_key = :dimension, active_question = CAST(:question AS jsonb),
                completed_at = CASE WHEN :completed THEN coalesce(completed_at, now()) ELSE NULL END
            WHERE id = :id AND user_id = :user_id AND revision = :revision
            RETURNING id
        """), {
            "id": view.id, "user_id": user_id, "revision": saved.revision,
            "status": "completed" if profile is not None else "active", "completed": profile is not None,
            "dimension": question.dimension if question else None,
            "question": question.model_dump_json() if question else None,
        })
        if changed is None:
            raise HTTPException(409, "建档信息已更新，请刷新后继续。")
        if turn is not None:
            connection.execute(text("""
                INSERT INTO profile_answers (
                    interview_id, user_id, request_id, question_key,
                    selected_options, raw_text, status, turn_number, question_snapshot
                )
                VALUES (
                    :id, :user_id, :request_id, :dimension,
                    CAST(:selected AS jsonb), :raw_text, :status, :turn_number, CAST(:snapshot AS jsonb)
                )
            """), {
                "id": view.id, "user_id": user_id, "request_id": turn.question.id, "dimension": turn.question.dimension,
                "selected": dumps(turn.selected, ensure_ascii=False),
                "raw_text": turn.text, "status": "skipped" if turn.skipped else "accepted",
                "turn_number": len(view.history) + 1, "snapshot": turn.question.model_dump_json(),
            })
        if profile is not None:
            write_profile(connection, user_id, profile, reason)

    return InterviewView(
        id=view.id, question=question, history=[*view.history, turn] if turn is not None else view.history,
        max_turns=view.max_turns, profile=profile,
    )
