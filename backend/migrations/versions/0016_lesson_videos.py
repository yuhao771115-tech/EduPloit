"""Store knowledge-point video jobs and their owner-scoped history."""

from alembic import op


revision = "0016_lesson_videos"
down_revision = "0015_diagram_documents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE lesson_video_jobs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            request_id uuid NOT NULL,
            prompt text NOT NULL,
            presenter text NOT NULL CHECK (presenter IN ('male', 'female')),
            status text NOT NULL DEFAULT 'queued'
                CHECK (status IN ('queued', 'planning', 'voicing', 'rendering', 'succeeded', 'failed')),
            plan jsonb CHECK (jsonb_typeof(plan) = 'object'),
            error text,
            duration_seconds real CHECK (duration_seconds > 0),
            lease_until timestamptz,
            attempts integer NOT NULL DEFAULT 0,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id, request_id)
        );
        CREATE INDEX ix_lesson_video_owner ON lesson_video_jobs (user_id, created_at DESC, id DESC);
        CREATE INDEX ix_lesson_video_due ON lesson_video_jobs (created_at, id)
            WHERE status IN ('queued', 'planning', 'voicing', 'rendering');
    """)


def downgrade() -> None:
    op.execute("DROP TABLE lesson_video_jobs")
