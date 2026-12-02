"""Track active study time, choices and completion for reading guides."""

from alembic import op


revision = "0029_course_reading"
down_revision = "0028_agent_history_deletion"
branch_labels = None
depends_on = None

TABLES = {
    "study_activity_sessions": "'handout', 'graph', 'video'",
    "study_resource_choices": "'handout', 'graph', 'video'",
    "study_resource_completions": "'handout', 'graph', 'video', 'practice'",
}


def upgrade() -> None:
    for table, kinds in TABLES.items():
        op.execute(f"""
            ALTER TABLE {table}
                DROP CONSTRAINT {table}_resource_type_check,
                ADD CONSTRAINT {table}_resource_type_check CHECK (resource_type IN ({kinds}, 'reading'))
        """)


def downgrade() -> None:
    op.execute("UPDATE study_activity_sessions SET resource_type = NULL WHERE resource_type = 'reading'")
    op.execute("DELETE FROM study_resource_choices WHERE resource_type = 'reading'")
    op.execute("DELETE FROM study_resource_completions WHERE resource_type = 'reading'")
    for table, kinds in TABLES.items():
        op.execute(f"""
            ALTER TABLE {table}
                DROP CONSTRAINT {table}_resource_type_check,
                ADD CONSTRAINT {table}_resource_type_check CHECK (resource_type IN ({kinds}))
        """)
