"""Persist structured course-tutor handouts with their chat turns."""

from alembic import op


revision = "0017_tutor_handouts"
down_revision = "0016_lesson_videos"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE learning_messages ADD COLUMN handout jsonb
            CHECK (handout IS NULL OR (role = 'assistant' AND jsonb_typeof(handout) = 'object'))
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE learning_messages DROP COLUMN handout")
