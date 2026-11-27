"""Persist owner-scoped course knowledge graph views."""

from alembic import op


revision = "0018_knowledge_graph_views"
down_revision = "0017_tutor_handouts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE knowledge_graph_views (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            request_id uuid NOT NULL,
            goal text NOT NULL,
            content jsonb NOT NULL CHECK (jsonb_typeof(content) = 'object'),
            UNIQUE (user_id, request_id)
        )
    """)


def downgrade() -> None:
    op.execute("DROP TABLE knowledge_graph_views")
