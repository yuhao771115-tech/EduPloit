"""Track jobs and question sets removed from agent histories."""

from alembic import op


revision = "0028_agent_history_deletion"
down_revision = "0027_recommendation_covers"
branch_labels = None
depends_on = None

HISTORY_TABLES = ("media_generation_jobs", "lesson_video_jobs", "course_practice_sets")


def upgrade() -> None:
    for table in HISTORY_TABLES:
        op.execute(f"ALTER TABLE {table} ADD COLUMN history_deleted_at timestamptz")


def downgrade() -> None:
    for table in HISTORY_TABLES:
        op.execute(f"ALTER TABLE {table} DROP COLUMN history_deleted_at")
