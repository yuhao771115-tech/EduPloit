"""Store profile evidence on the user message that supplied it."""

from alembic import op


revision = "0023_chat_profile_observations"
down_revision = "0022_assessed_tasks"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE learning_messages ADD COLUMN profile_observation jsonb
            CHECK (profile_observation IS NULL OR
                   (role = 'user' AND jsonb_typeof(profile_observation) = 'object'))
    """)


def downgrade() -> None:
    op.execute("ALTER TABLE learning_messages DROP COLUMN profile_observation")
