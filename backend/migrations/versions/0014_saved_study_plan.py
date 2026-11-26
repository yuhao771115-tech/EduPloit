"""Keep the latest generated checklist study plan for each account."""

from alembic import op


revision = "0014_saved_study_plan"
down_revision = "0013_plan_checklist"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE checklist_study_plans (
            user_id uuid PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
            requested_at timestamptz NOT NULL,
            task_digest text NOT NULL,
            content jsonb NOT NULL CHECK (jsonb_typeof(content) = 'object')
        );
    """)


def downgrade() -> None:
    op.execute("DROP TABLE checklist_study_plans")
