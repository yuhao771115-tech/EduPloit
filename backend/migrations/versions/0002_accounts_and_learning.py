"""Create account, interview, learner profile and learning conversation tables."""

from alembic import op


revision = "0002_accounts_and_learning"
down_revision = "0001_enable_pgvector"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE users (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            email_normalized text NOT NULL UNIQUE CHECK (email_normalized = lower(btrim(email_normalized)) AND email_normalized <> ''),
            password_hash text NOT NULL,
            display_name text NOT NULL,
            role text NOT NULL DEFAULT 'user' CHECK (role IN ('user', 'admin')),
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE auth_sessions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            token_hash text NOT NULL UNIQUE,
            expires_at timestamptz NOT NULL,
            revoked_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            CHECK (expires_at > created_at),
            CHECK (revoked_at IS NULL OR revoked_at >= created_at)
        );
        CREATE INDEX ix_auth_sessions_active ON auth_sessions (user_id, expires_at) WHERE revoked_at IS NULL;

        CREATE TABLE admin_audit_logs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            actor_user_id uuid NOT NULL REFERENCES users(id),
            action text NOT NULL,
            target_type text NOT NULL,
            target_id uuid,
            result text NOT NULL CHECK (result IN ('success', 'failed')),
            changed_fields jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(changed_fields) = 'object'),
            request_id uuid NOT NULL,
            occurred_at timestamptz NOT NULL DEFAULT now()
        );
        CREATE INDEX ix_admin_audit_logs_actor_time ON admin_audit_logs (actor_user_id, occurred_at DESC);

        CREATE TABLE knowledge_subjects (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            slug text NOT NULL UNIQUE,
            display_name text NOT NULL,
            category text NOT NULL CHECK (category IN ('course', 'competition', 'research', 'other')),
            aliases jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(aliases) = 'array'),
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'disabled')),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE questionnaire_versions (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            version integer NOT NULL UNIQUE CHECK (version > 0),
            status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'retired')),
            questions jsonb NOT NULL CHECK (jsonb_typeof(questions) = 'array'),
            published_at timestamptz,
            created_by uuid REFERENCES users(id),
            created_at timestamptz NOT NULL DEFAULT now(),
            CHECK (status <> 'published' OR published_at IS NOT NULL)
        );
        CREATE UNIQUE INDEX uq_questionnaire_one_published ON questionnaire_versions (status) WHERE status = 'published';

        CREATE TABLE learner_profiles (
            user_id uuid PRIMARY KEY REFERENCES users(id),
            current_version integer NOT NULL CHECK (current_version > 0),
            updated_at timestamptz NOT NULL DEFAULT now()
        );

        CREATE TABLE profile_versions (
            user_id uuid NOT NULL REFERENCES learner_profiles(user_id),
            version integer NOT NULL CHECK (version > 0),
            snapshot jsonb NOT NULL CHECK (jsonb_typeof(snapshot) = 'object'),
            change_summary text,
            created_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (user_id, version)
        );
        ALTER TABLE learner_profiles ADD CONSTRAINT fk_learner_profiles_current_version
            FOREIGN KEY (user_id, current_version) REFERENCES profile_versions(user_id, version)
            DEFERRABLE INITIALLY DEFERRED;

        CREATE TABLE profile_subjects (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES learner_profiles(user_id),
            subject_id uuid REFERENCES knowledge_subjects(id),
            display_name text NOT NULL,
            normalized_name text NOT NULL,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (id, user_id)
        );
        CREATE UNIQUE INDEX uq_profile_subjects_catalog ON profile_subjects (user_id, subject_id) WHERE subject_id IS NOT NULL;
        CREATE UNIQUE INDEX uq_profile_subjects_custom ON profile_subjects (user_id, normalized_name) WHERE subject_id IS NULL;

        CREATE TABLE profile_interviews (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            questionnaire_version_id uuid NOT NULL REFERENCES questionnaire_versions(id),
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed', 'abandoned')),
            active_question_key text,
            active_profile_subject_id uuid,
            revision integer NOT NULL DEFAULT 0 CHECK (revision >= 0),
            completed_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (id, user_id),
            FOREIGN KEY (active_profile_subject_id, user_id) REFERENCES profile_subjects(id, user_id),
            CHECK ((status = 'completed') = (completed_at IS NOT NULL))
        );
        CREATE UNIQUE INDEX uq_profile_interviews_one_active ON profile_interviews (user_id) WHERE status = 'active';
        CREATE INDEX ix_profile_interviews_user_time ON profile_interviews (user_id, created_at DESC);

        CREATE TABLE profile_answers (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            interview_id uuid NOT NULL,
            user_id uuid NOT NULL,
            request_id uuid NOT NULL,
            question_key text NOT NULL,
            profile_subject_id uuid,
            selected_options jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(selected_options) = 'array'),
            raw_text text,
            candidate_payload jsonb,
            accepted_payload jsonb,
            status text NOT NULL CHECK (status IN ('pending_confirmation', 'accepted', 'skipped', 'unresolved')),
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (id, user_id),
            UNIQUE (interview_id, request_id),
            FOREIGN KEY (interview_id, user_id) REFERENCES profile_interviews(id, user_id),
            FOREIGN KEY (profile_subject_id, user_id) REFERENCES profile_subjects(id, user_id)
        );
        CREATE INDEX ix_profile_answers_interview_time ON profile_answers (interview_id, created_at);

        CREATE TABLE profile_evidence (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            field_key text NOT NULL,
            profile_subject_id uuid,
            skill_key text,
            source_kind text NOT NULL CHECK (source_kind IN ('answer', 'attempt', 'self_correction')),
            answer_id uuid,
            attempt_id uuid,
            quote text NOT NULL,
            occurred_at timestamptz NOT NULL DEFAULT now(),
            FOREIGN KEY (profile_subject_id, user_id) REFERENCES profile_subjects(id, user_id),
            FOREIGN KEY (answer_id, user_id) REFERENCES profile_answers(id, user_id),
            CHECK ((source_kind = 'answer') = (answer_id IS NOT NULL)),
            CHECK ((source_kind = 'attempt') = (attempt_id IS NOT NULL))
        );
        CREATE INDEX ix_profile_evidence_user_subject_skill_time
            ON profile_evidence (user_id, profile_subject_id, skill_key, occurred_at DESC);

        CREATE TABLE learning_conversations (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            kind text NOT NULL CHECK (kind IN ('study', 'tutor')),
            title text NOT NULL,
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (id, user_id)
        );
        CREATE INDEX ix_learning_conversations_user_kind_time
            ON learning_conversations (user_id, kind, status, updated_at DESC);

        CREATE TABLE learning_messages (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            conversation_id uuid NOT NULL REFERENCES learning_conversations(id),
            role text NOT NULL CHECK (role IN ('user', 'assistant', 'system')),
            content text NOT NULL,
            attachments jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(attachments) = 'array'),
            request_id uuid,
            sequence_no bigint GENERATED ALWAYS AS IDENTITY UNIQUE,
            created_at timestamptz NOT NULL DEFAULT now(),
            CHECK (role <> 'user' OR request_id IS NOT NULL)
        );
        CREATE UNIQUE INDEX uq_learning_messages_user_request ON learning_messages (conversation_id, request_id) WHERE role = 'user';
        CREATE INDEX ix_learning_messages_conversation_time ON learning_messages (conversation_id, created_at, sequence_no);

        CREATE TABLE learning_tasks (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            conversation_id uuid NOT NULL UNIQUE,
            user_id uuid NOT NULL REFERENCES users(id),
            subject_id uuid REFERENCES knowledge_subjects(id),
            goal text NOT NULL,
            scenario text NOT NULL CHECK (scenario IN ('course', 'competition', 'research')),
            completion_criteria jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(completion_criteria) = 'array'),
            overrides jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(overrides) = 'object'),
            status text NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed', 'archived')),
            version integer NOT NULL DEFAULT 1 CHECK (version > 0),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (id, user_id),
            FOREIGN KEY (conversation_id, user_id) REFERENCES learning_conversations(id, user_id)
        );
        CREATE INDEX ix_learning_tasks_user_status_time ON learning_tasks (user_id, status, updated_at DESC);
    """)


def downgrade() -> None:
    op.execute("""
        DROP TABLE learning_tasks, learning_messages, learning_conversations;
        DROP TABLE profile_evidence, profile_answers, profile_interviews, profile_subjects;
        ALTER TABLE learner_profiles DROP CONSTRAINT fk_learner_profiles_current_version;
        DROP TABLE profile_versions, learner_profiles, questionnaire_versions, knowledge_subjects;
        DROP TABLE admin_audit_logs, auth_sessions, users;
    """)
