"""Record completion of individual learning resources."""

from alembic import op


revision = "0024_course_resource_completion"
down_revision = "0023_chat_profile_observations"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE study_activity_sessions ADD COLUMN resource_type text
            CHECK (resource_type IN ('handout', 'graph', 'video'));
        CREATE TABLE study_resource_completions (
            bundle_id uuid NOT NULL REFERENCES generation_jobs(id),
            user_id uuid NOT NULL REFERENCES users(id),
            resource_type text NOT NULL CHECK (resource_type IN ('handout', 'graph', 'video')),
            completed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            PRIMARY KEY (bundle_id, resource_type)
        );
        CREATE INDEX ix_study_resource_completions_owner
            ON study_resource_completions (user_id, completed_at);
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE study_resource_completions;
        ALTER TABLE study_activity_sessions DROP COLUMN resource_type;
    """)
