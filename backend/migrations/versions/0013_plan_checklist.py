"""Store personal checklist tasks and their reminder state."""

from alembic import op


revision = "0013_plan_checklist"
down_revision = "0012_custom_agent_order"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE plan_checklist_tasks (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            due_on date NOT NULL,
            title text NOT NULL CHECK (char_length(btrim(title)) BETWEEN 1 AND 120),
            notes text NOT NULL DEFAULT '' CHECK (char_length(notes) <= 1000),
            completed boolean NOT NULL DEFAULT false,
            reminder_read boolean NOT NULL DEFAULT false,
            created_at timestamptz NOT NULL DEFAULT clock_timestamp()
        );
        CREATE INDEX ix_plan_checklist_owner_date
            ON plan_checklist_tasks (user_id, due_on, created_at, id);
    """)


def downgrade() -> None:
    op.execute("DROP TABLE plan_checklist_tasks")
