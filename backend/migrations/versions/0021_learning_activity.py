"""Record bounded learning activity and profile changes from course conversations."""

from alembic import op


revision = "0021_learning_activity"
down_revision = "0020_course_resource_jobs"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE study_activity_sessions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            bundle_id uuid NOT NULL REFERENCES generation_jobs(id),
            user_id uuid NOT NULL REFERENCES users(id),
            started_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            last_seen_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            last_sequence integer NOT NULL DEFAULT 0
        );
        CREATE TABLE study_activity_intervals (
            session_id uuid NOT NULL REFERENCES study_activity_sessions(id),
            sequence integer NOT NULL,
            started_at timestamptz NOT NULL,
            ended_at timestamptz NOT NULL CHECK (ended_at > started_at),
            PRIMARY KEY (session_id, sequence)
        );
        CREATE INDEX ix_study_activity_owner ON study_activity_sessions (user_id, started_at);
        CREATE INDEX ix_study_activity_end ON study_activity_intervals (ended_at);

        CREATE TABLE study_resource_choices (
            bundle_id uuid PRIMARY KEY REFERENCES generation_jobs(id),
            user_id uuid NOT NULL REFERENCES users(id),
            resource_type text NOT NULL CHECK (resource_type IN ('handout', 'graph', 'video')),
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX ix_study_resource_choices_owner ON study_resource_choices (user_id, created_at);

        CREATE TABLE study_course_corrections (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            bundle_id uuid NOT NULL REFERENCES generation_jobs(id),
            user_id uuid NOT NULL REFERENCES users(id),
            subject text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX ix_study_course_correction_bundle ON study_course_corrections (bundle_id, id DESC);

        CREATE TABLE study_profile_suggestions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            source_message_id uuid NOT NULL UNIQUE REFERENCES learning_messages(id),
            profile_version integer NOT NULL,
            change jsonb NOT NULL,
            status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'accepted', 'dismissed')),
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (user_id, profile_version) REFERENCES profile_versions(user_id, version)
        );
        CREATE INDEX ix_study_profile_suggestions_owner ON study_profile_suggestions (user_id, status);
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE study_profile_suggestions, study_course_corrections, study_resource_choices,
            study_activity_intervals, study_activity_sessions
    """)
