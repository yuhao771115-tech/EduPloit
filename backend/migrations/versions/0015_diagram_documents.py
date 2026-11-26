"""Save computer diagrams by account."""

from alembic import op


revision = "0015_diagram_documents"
down_revision = "0014_saved_study_plan"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE diagram_documents (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES users(id),
            graph jsonb NOT NULL CHECK (jsonb_typeof(graph) = 'object'),
            description text NOT NULL,
            code text NOT NULL,
            revision integer NOT NULL DEFAULT 1 CHECK (revision > 0),
            updated_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_diagram_documents_owner ON diagram_documents (user_id, updated_at DESC, id);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE diagram_documents")
