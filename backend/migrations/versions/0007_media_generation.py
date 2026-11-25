"""Store asynchronous media tasks and their owner-scoped history."""

from alembic import op


revision = "0007_media_generation"
down_revision = "0006_presentation_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE media_generation_jobs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            request_id uuid NOT NULL,
            kind text NOT NULL CHECK (kind IN ('image', 'video')),
            prompt text NOT NULL,
            ratio text NOT NULL CHECK (ratio IN ('1:1', '16:9', '9:16')),
            duration integer,
            status text NOT NULL DEFAULT 'submitting'
                CHECK (status IN ('submitting', 'queued', 'running', 'succeeded', 'failed')),
            provider_task_id text,
            error text,
            next_poll_at timestamptz NOT NULL DEFAULT now(),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id, request_id),
            CHECK ((kind = 'image' AND duration IS NULL) OR (kind = 'video' AND duration IN (5, 10) AND duration IS NOT NULL))
        );
        CREATE INDEX ix_media_jobs_owner ON media_generation_jobs (user_id, kind, created_at DESC, id DESC);
        CREATE INDEX ix_media_jobs_due ON media_generation_jobs (next_poll_at)
            WHERE status IN ('submitting', 'queued', 'running');
    """)


def downgrade() -> None:
    op.execute("DROP TABLE media_generation_jobs")
