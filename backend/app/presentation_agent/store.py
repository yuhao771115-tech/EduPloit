from collections.abc import Sequence
from uuid import UUID

from fastapi import HTTPException
from sqlalchemy import text
from sqlalchemy.engine import Connection

from app import database
from app.presentation_agent.models import (
    Outline,
    PresentationDocument,
    SavedMessage,
    ThreadSummary,
    VersionOrigin,
    VersionSummary,
)


class StoredVersion(VersionSummary):
    document: PresentationDocument


class Workspace(ThreadSummary):
    revision: int
    outline: Outline | None
    messages: list[SavedMessage]
    versions: list[VersionSummary]
    latest: StoredVersion | None


def list_workspaces(user_id: UUID) -> list[ThreadSummary]:
    with database.get_engine().connect() as connection:
        rows = connection.execute(text("""
            SELECT t.id, t.title, t.updated_at,
                   (SELECT max(v.version) FROM presentation_versions v WHERE v.thread_id = t.id) AS latest_version
            FROM presentation_threads t WHERE t.user_id = :user_id ORDER BY t.updated_at DESC, t.id DESC
        """), {"user_id": user_id}).mappings()
        return [ThreadSummary.model_validate(row) for row in rows]


def read_workspace(connection: Connection, user_id: UUID, thread_id: UUID) -> Workspace:
    row = connection.execute(text("""
        SELECT t.id, t.title, t.updated_at, t.outline, t.revision, latest.version AS latest_version,
               to_jsonb(latest) AS latest,
               coalesce((SELECT jsonb_agg(jsonb_build_object(
                   'role', m.role, 'content', m.content, 'version', m.version
               ) ORDER BY m.id) FROM presentation_messages m WHERE m.thread_id = t.id), '[]'::jsonb) AS messages,
               coalesce((SELECT jsonb_agg(jsonb_build_object(
                   'id', v.id, 'version', v.version, 'origin', v.origin, 'created_at', v.created_at
               ) ORDER BY v.version DESC) FROM presentation_versions v WHERE v.thread_id = t.id), '[]'::jsonb) AS versions
        FROM presentation_threads t
        LEFT JOIN LATERAL (
            SELECT v.id, v.version, v.document, v.origin, v.created_at
            FROM presentation_versions v WHERE v.thread_id = t.id ORDER BY v.version DESC LIMIT 1
        ) latest ON true
        WHERE t.user_id = :user_id AND t.id = :thread_id
    """), {"user_id": user_id, "thread_id": thread_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "未找到这条 PPT 对话。")
    return Workspace.model_validate(row)


def get_workspace(user_id: UUID, thread_id: UUID) -> Workspace:
    with database.get_engine().connect() as connection:
        return read_workspace(connection, user_id, thread_id)


def insert_workspace(connection: Connection, user_id: UUID) -> UUID:
    return connection.execute(text("""
        INSERT INTO presentation_threads (user_id) VALUES (:user_id) RETURNING id
    """), {"user_id": user_id}).scalar_one()


def create_workspace(user_id: UUID) -> Workspace:
    with database.get_engine().begin() as connection:
        return read_workspace(connection, user_id, insert_workspace(connection, user_id))


def delete_workspace(user_id: UUID, thread_id: UUID) -> None:
    with database.get_engine().begin() as connection:
        deleted = connection.scalar(text("""
            DELETE FROM presentation_threads WHERE id = :id AND user_id = :user_id RETURNING id
        """), {"id": thread_id, "user_id": user_id})
        if deleted is None:
            raise HTTPException(404, "未找到这条 PPT 对话。")


def check_revision(workspace: Workspace, revision: int) -> None:
    if workspace.revision != revision:
        raise HTTPException(409, "这条 PPT 对话已在其他页面更新，请重新打开历史记录后再试。")


def save_workspace(
    user_id: UUID,
    workspace: Workspace,
    *,
    outline: Outline | None,
    title: str,
    messages: Sequence[SavedMessage] = (),
    document: PresentationDocument | None = None,
    origin: VersionOrigin = "generated",
    version_message: str | None = None,
) -> Workspace:
    with database.get_engine().begin() as connection:
        changed = connection.scalar(text("""
            UPDATE presentation_threads SET title = :title, outline = CAST(:outline AS jsonb),
                revision = revision + 1, updated_at = now()
            WHERE id = :thread_id AND user_id = :user_id AND revision = :revision
            RETURNING id
        """), {
            "title": title, "outline": outline.model_dump_json() if outline else None, "thread_id": workspace.id,
            "user_id": user_id, "revision": workspace.revision,
        })
        if changed is None:
            check_revision(read_workspace(connection, user_id, workspace.id), workspace.revision)
        records = list(messages)
        if document is not None:
            version = (workspace.latest_version or 0) + 1
            connection.execute(text("""
                INSERT INTO presentation_versions (thread_id, version, document, origin)
                VALUES (:thread_id, :version, CAST(:document AS jsonb), :origin)
            """), {"thread_id": workspace.id, "version": version, "document": document.model_dump_json(), "origin": origin})
            if version_message:
                records.append(SavedMessage(role="assistant", content=version_message, version=version))
        if records:
            connection.execute(text("""
                INSERT INTO presentation_messages (thread_id, role, content, version)
                VALUES (:thread_id, :role, :content, :version)
            """), [{"thread_id": workspace.id, **message.model_dump()} for message in records])
        return read_workspace(connection, user_id, workspace.id)


def find_version(user_id: UUID, deck_id: UUID) -> StoredVersion:
    with database.get_engine().connect() as connection:
        row = connection.execute(text("""
            SELECT v.id, v.version, v.document, v.origin, v.created_at
            FROM presentation_versions v JOIN presentation_threads t ON t.id = v.thread_id
            WHERE v.id = :id AND t.user_id = :user_id
        """), {"id": deck_id, "user_id": user_id}).mappings().one_or_none()
    if row is None:
        raise HTTPException(404, "未找到这份演示文稿。")
    return StoredVersion.model_validate(row)
