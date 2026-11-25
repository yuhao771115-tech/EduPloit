"""Store versioned presentation templates and their style embeddings."""

from alembic import op


revision = "0009_presentation_templates"
down_revision = "0008_algorithm_bank"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE presentation_templates (
            slug text NOT NULL,
            version integer NOT NULL CHECK (version > 0),
            description text NOT NULL,
            specification jsonb NOT NULL CHECK (jsonb_typeof(specification) = 'object'),
            source_sha256 text NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
            source_filename text NOT NULL,
            embedding_model text NOT NULL,
            embedding vector(1024) NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (slug, version)
        );
    """)


def downgrade() -> None:
    op.execute("DROP TABLE presentation_templates")
