"""Persist course training sets, answers and question-family exposure."""

from alembic import op


revision = "0025_course_practice"
down_revision = "0024_course_resource_completion"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE course_practice_sets (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            request_id uuid NOT NULL,
            job_id uuid REFERENCES generation_jobs(id),
            task_id uuid,
            resource_id uuid,
            profile_version integer,
            plan jsonb NOT NULL,
            questions jsonb NOT NULL,
            draft jsonb NOT NULL DEFAULT '{}',
            hints jsonb NOT NULL DEFAULT '[]',
            submission jsonb,
            submission_request_id uuid,
            created_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (task_id, user_id) REFERENCES learning_tasks(id, user_id),
            FOREIGN KEY (resource_id, task_id, user_id) REFERENCES learning_resources(id, task_id, user_id),
            FOREIGN KEY (user_id, profile_version) REFERENCES profile_versions(user_id, version)
        );
        CREATE INDEX ix_course_practice_owner ON course_practice_sets (user_id, created_at DESC);
        CREATE UNIQUE INDEX uq_course_practice_request ON course_practice_sets (user_id, request_id, (job_id IS NULL));
        CREATE TABLE course_practice_families (
            user_id uuid NOT NULL REFERENCES users(id),
            family text NOT NULL,
            PRIMARY KEY (user_id, family)
        );
        ALTER TABLE study_resource_completions DROP CONSTRAINT study_resource_completions_resource_type_check;
        ALTER TABLE study_resource_completions ADD CONSTRAINT study_resource_completions_resource_type_check
            CHECK (resource_type IN ('handout', 'graph', 'video', 'practice'));
    """)


def downgrade() -> None:
    op.execute("""
        DELETE FROM study_resource_completions WHERE resource_type = 'practice';
        ALTER TABLE study_resource_completions DROP CONSTRAINT study_resource_completions_resource_type_check;
        ALTER TABLE study_resource_completions ADD CONSTRAINT study_resource_completions_resource_type_check
            CHECK (resource_type IN ('handout', 'graph', 'video'));
        DROP TABLE course_practice_families, course_practice_sets;
    """)
