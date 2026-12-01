from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text

from app import database
from app.media_agent.models import GenerateMedia, MediaJob, MediaKind, MediaStatus


def list_jobs(user_id: UUID, kind: MediaKind) -> list[MediaJob]:
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT * FROM media_generation_jobs WHERE user_id = :user_id AND kind = :kind AND history_deleted_at IS NULL
            ORDER BY created_at DESC, id DESC LIMIT 50
        """), {"user_id": user_id, "kind": kind}).mappings()
        return [MediaJob.model_validate(row) for row in rows]


def get_job(user_id: UUID, job_id: UUID) -> MediaJob:
    with database.get_engine().connect() as connection:
        row = connection.execute(text("""
            SELECT * FROM media_generation_jobs WHERE user_id = :user_id AND id = :id AND history_deleted_at IS NULL
        """), {"user_id": user_id, "id": job_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "未找到这条生成任务。")
    return MediaJob.model_validate(row)


def reserve(user_id: UUID, request: GenerateMedia) -> tuple[MediaJob, bool]:
    params = {"user_id": user_id, **request.model_dump()}
    with database.get_engine().begin() as connection:
        row = connection.execute(text("""
            INSERT INTO media_generation_jobs (user_id, request_id, kind, prompt, ratio, duration, next_poll_at)
            VALUES (:user_id, :request_id, :kind, :prompt, :ratio, :duration, now() + interval '2 minutes')
            ON CONFLICT (user_id, request_id) DO NOTHING RETURNING *
        """), params).mappings().one_or_none()
        if row is not None:
            return MediaJob.model_validate(row), True
        row = connection.execute(text("""
            SELECT * FROM media_generation_jobs WHERE user_id = :user_id AND request_id = :request_id
        """), params).mappings().one()
    job = MediaJob.model_validate(row)
    if job.history_deleted_at is not None:
        raise HTTPException(404, "这条生成记录已删除。")
    if (job.kind, job.prompt, job.ratio, job.duration) != (request.kind, request.prompt, request.ratio, request.duration):
        raise HTTPException(409, "请求编号已用于另一项生成任务。")
    return job, False


def delete_job(user_id: UUID, job_id: UUID, kind: MediaKind) -> None:
    with database.get_engine().begin() as connection:
        deleted = connection.scalar(text("""
            UPDATE media_generation_jobs SET history_deleted_at = now()
            WHERE id = :id AND user_id = :user_id AND kind = :kind AND history_deleted_at IS NULL RETURNING id
        """), {"id": job_id, "user_id": user_id, "kind": kind})
        if deleted is None:
            raise HTTPException(404, "未找到这条生成任务。")


def finish_submission(job_id: UUID, *, provider_id: str | None = None, error: str | None = None) -> MediaJob:
    with database.get_engine().begin() as connection:
        row = connection.execute(text("""
            UPDATE media_generation_jobs SET provider_task_id = :provider_id, status = :status,
                error = :error, updated_at = now(), next_poll_at = now()
            WHERE id = :id AND status = 'submitting' RETURNING *
        """), {"id": job_id, "provider_id": provider_id, "status": "queued" if provider_id else "failed", "error": error}
        ).mappings().one_or_none()
        if row is None:
            row = connection.execute(text("SELECT * FROM media_generation_jobs WHERE id = :id"), {"id": job_id}).mappings().one()
    return MediaJob.model_validate(row)


def claim_jobs() -> list[MediaJob]:
    with database.get_engine().begin() as connection:
        connection.execute(text("""
            UPDATE media_generation_jobs
            SET status = 'failed', error = '任务提交中断，可以重新生成。', updated_at = now()
            WHERE status = 'submitting' AND next_poll_at <= now()
        """))
        rows = connection.execute(text("""
            WITH due AS (
                SELECT id FROM media_generation_jobs
                WHERE status IN ('queued', 'running') AND next_poll_at <= now()
                ORDER BY next_poll_at LIMIT 3 FOR UPDATE SKIP LOCKED
            )
            UPDATE media_generation_jobs j SET next_poll_at = now() + interval '2 minutes'
            FROM due WHERE j.id = due.id RETURNING j.*
        """)).mappings()
        return [MediaJob.model_validate(row) for row in rows]


def update_status(job: MediaJob, status: MediaStatus, *, error: str | None = None, delay: int = 0) -> None:
    with database.get_engine().begin() as connection:
        connection.execute(text("""
            UPDATE media_generation_jobs SET status = :status, error = :error, updated_at = now(),
                next_poll_at = now() + :delay * interval '1 second'
            WHERE id = :id AND next_poll_at = :lease AND status IN ('queued', 'running')
        """), {"id": job.id, "lease": job.next_poll_at, "status": status, "error": error, "delay": delay})
