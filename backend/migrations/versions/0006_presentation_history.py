"""Save presentation conversations and editable document versions."""

from alembic import op


revision = "0006_presentation_history"
down_revision = "0005_persist_workspace"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE presentation_threads (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            title text NOT NULL DEFAULT '新对话',
            outline jsonb CHECK (jsonb_typeof(outline) = 'object'),
            revision integer NOT NULL DEFAULT 0 CHECK (revision >= 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_presentation_threads_owner_time ON presentation_threads (user_id, updated_at DESC);

        CREATE TABLE presentation_versions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            thread_id uuid NOT NULL REFERENCES presentation_threads(id) ON DELETE CASCADE,
            version integer NOT NULL CHECK (version > 0),
            document jsonb NOT NULL CHECK (jsonb_typeof(document) = 'object'),
            origin text NOT NULL CHECK (origin IN ('generated', 'manual', 'ai')),
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (thread_id, version)
        );

        CREATE TABLE presentation_messages (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            thread_id uuid NOT NULL REFERENCES presentation_threads(id) ON DELETE CASCADE,
            role text NOT NULL CHECK (role IN ('user', 'assistant')),
            content text NOT NULL,
            version integer,
            FOREIGN KEY (thread_id, version) REFERENCES presentation_versions(thread_id, version) ON DELETE CASCADE
        );
        CREATE INDEX ix_presentation_messages_thread_id ON presentation_messages (thread_id, id);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE presentation_messages, presentation_versions, presentation_threads")
