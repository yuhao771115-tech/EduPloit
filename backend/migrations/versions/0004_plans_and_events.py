"""Create learning plans and ordered resource generation events."""

from alembic import op


revision = "0004_plans_and_events"
down_revision = "0003_materials_and_attempts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE generation_job_events (
            job_id uuid NOT NULL REFERENCES generation_jobs(id),
            sequence integer NOT NULL CHECK (sequence > 0),
            event_type text NOT NULL,
            payload jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(payload) = 'object'),
            occurred_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (job_id, sequence)
        );

        CREATE TABLE learning_plans (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            task_id uuid NOT NULL,
            user_id uuid NOT NULL,
            version integer NOT NULL CHECK (version > 0),
            profile_version integer,
            status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'active', 'completed', 'archived')),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (task_id, version),
            UNIQUE (id, task_id, user_id),
            FOREIGN KEY (task_id, user_id) REFERENCES learning_tasks(id, user_id),
            FOREIGN KEY (user_id, profile_version) REFERENCES profile_versions(user_id, version)
        );

        CREATE TABLE learning_plan_steps (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            plan_id uuid NOT NULL,
            task_id uuid NOT NULL,
            user_id uuid NOT NULL,
            ordinal integer NOT NULL CHECK (ordinal > 0),
            title text NOT NULL,
            skill_key text,
            status text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'in_progress', 'completed', 'skipped')),
            estimated_minutes integer CHECK (estimated_minutes > 0),
            confirmed_at timestamptz,
            due_at timestamptz,
            completed_at timestamptz,
            UNIQUE (plan_id, ordinal),
            UNIQUE (id, task_id, user_id),
            FOREIGN KEY (plan_id, task_id, user_id) REFERENCES learning_plans(id, task_id, user_id),
            CHECK ((status = 'completed') = (completed_at IS NOT NULL)),
            CHECK (due_at IS NULL OR (confirmed_at IS NOT NULL AND due_at >= confirmed_at))
        );
        CREATE INDEX ix_learning_plan_steps_user_due ON learning_plan_steps (user_id, due_at) WHERE confirmed_at IS NOT NULL;

        CREATE TABLE learning_step_resources (
            step_id uuid NOT NULL,
            resource_id uuid NOT NULL,
            task_id uuid NOT NULL,
            user_id uuid NOT NULL,
            PRIMARY KEY (step_id, resource_id),
            FOREIGN KEY (step_id, task_id, user_id) REFERENCES learning_plan_steps(id, task_id, user_id),
            FOREIGN KEY (resource_id, task_id, user_id) REFERENCES learning_resources(id, task_id, user_id)
        );
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE learning_step_resources, learning_plan_steps, learning_plans, generation_job_events;
    """)
