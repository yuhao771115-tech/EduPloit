from pathlib import Path
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import database
from app.lesson_video.models import CreateLesson, LessonJob, LessonPlan, Status


def list_jobs(user_id: UUID) -> list[LessonJob]:
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT * FROM lesson_video_jobs WHERE user_id = :user_id AND history_deleted_at IS NULL
            ORDER BY created_at DESC, id DESC LIMIT 50
        """), {"user_id": user_id}).mappings()
        return [LessonJob.model_validate(row) for row in rows]


def get_job(user_id: UUID, job_id: UUID, *, allow_course_video: bool = False) -> LessonJob:
    with database.get_engine().connect() as connection:
        row = connection.execute(text("""
            SELECT v.* FROM lesson_video_jobs v WHERE v.user_id = :user_id AND v.id = :id
                AND (v.history_deleted_at IS NULL OR (:allow_course_video AND EXISTS (
                    SELECT 1 FROM generation_job_items i WHERE i.lesson_job_id = v.id AND i.user_id = v.user_id
                )))
        """), {"user_id": user_id, "id": job_id, "allow_course_video": allow_course_video}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "未找到这条讲解视频任务。")
    return LessonJob.model_validate(row)


def reserve(user_id: UUID, request: CreateLesson) -> LessonJob:
    with database.get_engine().begin() as connection:
        job = reserve_on(connection, user_id, request)
        if job.history_deleted_at is not None:
            raise HTTPException(404, "这条讲解视频记录已删除。")
        return job


def delete_job(user_id: UUID, job_id: UUID) -> None:
    with database.get_engine().begin() as connection:
        deleted = connection.scalar(text("""
            UPDATE lesson_video_jobs SET history_deleted_at = now()
            WHERE id = :id AND user_id = :user_id AND history_deleted_at IS NULL RETURNING id
        """), {"id": job_id, "user_id": user_id})
        if deleted is None:
            raise HTTPException(404, "未找到这条讲解视频任务。")


def reserve_on(connection: Connection, user_id: UUID, request: CreateLesson, plan: LessonPlan | None = None) -> LessonJob:
    params = {"user_id": user_id, **request.model_dump(), "plan": plan.model_dump_json() if plan else None}
    row = connection.execute(text("""
        INSERT INTO lesson_video_jobs (user_id, request_id, prompt, presenter, plan)
        VALUES (:user_id, :request_id, :prompt, :presenter, CAST(:plan AS jsonb))
        ON CONFLICT (user_id, request_id) DO NOTHING RETURNING *
    """), params).mappings().one_or_none()
    if row is None:
        row = connection.execute(text("""
            SELECT * FROM lesson_video_jobs WHERE user_id = :user_id AND request_id = :request_id
        """), params).mappings().one()
    job = LessonJob.model_validate(row)
    if (job.prompt, job.presenter) != (request.prompt, request.presenter):
        raise HTTPException(409, "请求编号已用于另一条视频任务。")
    return job


def claim() -> LessonJob | None:
    with database.get_engine().begin() as connection:
        connection.execute(text("""
            UPDATE lesson_video_jobs SET status = 'failed', lease_until = NULL, updated_at = now(),
                error = '视频生成多次中断，请重新提交。'
            WHERE status IN ('planning', 'voicing', 'rendering') AND lease_until <= now() AND attempts >= 2
        """))
        row = connection.execute(text("""
            WITH next_job AS (
                SELECT id FROM lesson_video_jobs
                WHERE status = 'queued' OR (status IN ('planning', 'voicing', 'rendering') AND lease_until <= now())
                ORDER BY created_at, id LIMIT 1 FOR UPDATE SKIP LOCKED
            )
            UPDATE lesson_video_jobs j SET status = 'planning', error = NULL, updated_at = now(),
                lease_until = now() + interval '6 minutes', attempts = attempts + 1
            FROM next_job WHERE j.id = next_job.id RETURNING j.*
        """)).mappings().one_or_none()
    return LessonJob.model_validate(row) if row is not None else None


def update(job: LessonJob, status: Status, *, plan: LessonPlan | None = None, error: str | None = None) -> bool:
    with database.get_engine().begin() as connection:
        result = connection.execute(text("""
            UPDATE lesson_video_jobs SET status = :status, updated_at = now(), error = :error,
                plan = coalesce(CAST(:plan AS jsonb), plan),
                lease_until = CASE WHEN :status IN ('queued', 'failed') THEN NULL ELSE lease_until END
            WHERE id = :id AND lease_until = :lease AND status IN ('planning', 'voicing', 'rendering')
        """), {
            "id": job.id, "status": status, "lease": job.lease_until, "error": error,
            "plan": plan.model_dump_json() if plan else None,
        })
        return result.rowcount == 1


def publish(job: LessonJob, draft: Path, destination: Path, seconds: float) -> None:
    with database.get_engine().begin() as connection:
        owned = connection.scalar(text("""
            SELECT id FROM lesson_video_jobs
            WHERE id = :id AND lease_until = :lease AND status = 'rendering' FOR UPDATE
        """), {"id": job.id, "lease": job.lease_until})
        if owned is None:
            return
        draft.replace(destination)
        connection.execute(text("""
            UPDATE lesson_video_jobs SET status = 'succeeded', duration_seconds = :seconds,
                lease_until = NULL, updated_at = now()
            WHERE id = :id
        """), {"id": job.id, "seconds": seconds})
