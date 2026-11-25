"""Store private custom agents and associate their conversations."""

from alembic import op


revision = "0011_custom_agents"
down_revision = "0010_english_chat"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE custom_agents (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            name text NOT NULL CHECK (char_length(name) BETWEEN 1 AND 48),
            role_prompt text NOT NULL CHECK (char_length(role_prompt) BETWEEN 1 AND 4000),
            greeting text NOT NULL DEFAULT '' CHECK (char_length(greeting) <= 280),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (id, user_id)
        );
        CREATE INDEX ix_custom_agents_owner_time ON custom_agents (user_id, updated_at DESC, id);
        ALTER TABLE learning_conversations
            ADD COLUMN custom_agent_id uuid,
            DROP CONSTRAINT learning_conversations_kind_check,
            ADD CONSTRAINT learning_conversations_kind_check CHECK (kind IN ('study', 'tutor', 'english', 'custom')),
            ADD CONSTRAINT ck_learning_conversations_custom_scope CHECK ((kind = 'custom') = (custom_agent_id IS NOT NULL)),
            ADD CONSTRAINT fk_learning_conversations_custom_owner
                FOREIGN KEY (custom_agent_id, user_id) REFERENCES custom_agents (id, user_id);
        CREATE INDEX ix_learning_conversations_custom_time
            ON learning_conversations (custom_agent_id, user_id, updated_at DESC) WHERE kind = 'custom';
    """)


def downgrade() -> None:
    op.execute("""
        DROP INDEX ix_learning_conversations_custom_time;
        ALTER TABLE learning_conversations
            DROP CONSTRAINT learning_conversations_kind_check,
            ADD CONSTRAINT learning_conversations_kind_check CHECK (kind IN ('study', 'tutor', 'english')),
            DROP CONSTRAINT ck_learning_conversations_custom_scope,
            DROP CONSTRAINT fk_learning_conversations_custom_owner,
            DROP COLUMN custom_agent_id;
        DROP TABLE custom_agents;
    """)
