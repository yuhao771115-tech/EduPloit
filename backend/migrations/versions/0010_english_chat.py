"""Add English practice to the existing learning conversation types."""

from alembic import op


revision = "0010_english_chat"
down_revision = "0009_presentation_templates"
branch_labels = None
depends_on = None


def change_conversation_types(condition: str) -> None:
    op.drop_constraint("learning_conversations_kind_check", "learning_conversations", type_="check")
    op.create_check_constraint("learning_conversations_kind_check", "learning_conversations", condition)


def upgrade() -> None:
    change_conversation_types("kind IN ('study', 'tutor', 'english')")


def downgrade() -> None:
    change_conversation_types("kind IN ('study', 'tutor')")
