"""Freeze confirmed deadline and algorithm assistance evidence."""

from alembic import op


revision = "0022_assessed_tasks"
down_revision = "0021_learning_activity"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE plan_checklist_tasks ADD COLUMN assessed boolean NOT NULL DEFAULT false;
        CREATE TABLE checklist_assessment_steps (
            task_id uuid PRIMARY KEY,
            user_id uuid NOT NULL REFERENCES users(id),
            confirmed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
            due_at timestamptz NOT NULL,
            timezone text NOT NULL,
            completed_at timestamptz,
            CHECK (due_at > confirmed_at)
        );
        CREATE INDEX ix_checklist_assessment_owner_due ON checklist_assessment_steps (user_id, due_at);

        CREATE TABLE algorithm_problem_assistance (
            user_id uuid NOT NULL REFERENCES users(id),
            problem_id text NOT NULL,
            PRIMARY KEY (user_id, problem_id)
        );
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE algorithm_problem_assistance, checklist_assessment_steps;
        ALTER TABLE plan_checklist_tasks DROP COLUMN assessed;
    """)
