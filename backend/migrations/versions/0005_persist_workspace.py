"""Persist username accounts and the current learning workspace."""

from alembic import op


revision = "0005_persist_workspace"
down_revision = "0004_plans_and_events"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        ALTER TABLE users
            ALTER COLUMN email_normalized DROP NOT NULL,
            ADD COLUMN username_key text UNIQUE CHECK (username_key <> ''),
            ADD CONSTRAINT ck_users_login_identifier
                CHECK (email_normalized IS NOT NULL OR username_key IS NOT NULL);

        ALTER TABLE profile_interviews
            ADD COLUMN active_question jsonb CHECK (jsonb_typeof(active_question) = 'object');

        ALTER TABLE profile_answers
            ADD COLUMN turn_number integer CHECK (turn_number > 0),
            ADD COLUMN question_snapshot jsonb CHECK (jsonb_typeof(question_snapshot) = 'object'),
            ADD CONSTRAINT uq_profile_answers_turn UNIQUE (interview_id, turn_number);

        ALTER TABLE learning_conversations
            ADD COLUMN revision integer NOT NULL DEFAULT 0 CHECK (revision >= 0);

        INSERT INTO questionnaire_versions (id, version, status, questions, published_at)
        SELECT 'cffaeab8-ce30-45a2-a159-d030ff50013b', max_version + 1, 'published',
               '[{"mode":"generated","dimensions":["academic_background","knowledge_base","learning_goals",
                   "learning_difficulties","learning_time","resource_preferences","application_interests"]}]',
               now()
        FROM (SELECT coalesce(max(version), 0) AS max_version FROM questionnaire_versions) AS versions
        WHERE NOT EXISTS (SELECT 1 FROM questionnaire_versions WHERE status = 'published');
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE users ALTER COLUMN email_normalized SET NOT NULL;
        DELETE FROM questionnaire_versions WHERE id = 'cffaeab8-ce30-45a2-a159-d030ff50013b';
        ALTER TABLE learning_conversations DROP COLUMN revision;
        ALTER TABLE profile_answers
            DROP CONSTRAINT uq_profile_answers_turn,
            DROP COLUMN turn_number,
            DROP COLUMN question_snapshot;
        ALTER TABLE profile_interviews DROP COLUMN active_question;
        ALTER TABLE users DROP CONSTRAINT ck_users_login_identifier, DROP COLUMN username_key;
    """)
