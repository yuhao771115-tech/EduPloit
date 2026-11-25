"""Keep custom agents in creation order when their role is edited."""

from alembic import op


revision = "0012_custom_agent_order"
down_revision = "0011_custom_agents"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE custom_agents ADD COLUMN created_at timestamptz;
        UPDATE custom_agents SET created_at = updated_at;
        ALTER TABLE custom_agents ALTER COLUMN created_at SET NOT NULL,
            ALTER COLUMN created_at SET DEFAULT clock_timestamp();
        DROP INDEX ix_custom_agents_owner_time;
        CREATE INDEX ix_custom_agents_owner_order ON custom_agents (user_id, created_at, id);
    """)


def downgrade() -> None:
    op.execute("""
        DROP INDEX ix_custom_agents_owner_order;
        ALTER TABLE custom_agents DROP COLUMN created_at;
        CREATE INDEX ix_custom_agents_owner_time ON custom_agents (user_id, updated_at DESC, id);
    """)
