"""Record when new knowledge graphs are generated."""

from alembic import op


revision = "0019_knowledge_graph_history"
down_revision = "0018_knowledge_graph_views"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE knowledge_graph_views ADD COLUMN created_at timestamptz")
    op.execute("ALTER TABLE knowledge_graph_views ALTER COLUMN created_at SET DEFAULT now()")
    op.execute("""
        CREATE INDEX ix_knowledge_graph_views_user_time
        ON knowledge_graph_views (user_id, created_at DESC NULLS LAST, id DESC)
    """)


def downgrade() -> None:
    op.execute("DROP INDEX ix_knowledge_graph_views_user_time")
    op.execute("ALTER TABLE knowledge_graph_views DROP COLUMN created_at")
