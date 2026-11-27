"""Track course resource worker leases and lesson video jobs."""

from alembic import op


revision = "0020_course_resource_jobs"
down_revision = "0019_knowledge_graph_history"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE generation_job_items ADD COLUMN lease_until timestamptz,
            ADD COLUMN lesson_job_id uuid REFERENCES lesson_video_jobs(id)
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE generation_job_items DROP COLUMN lesson_job_id, DROP COLUMN lease_until")
