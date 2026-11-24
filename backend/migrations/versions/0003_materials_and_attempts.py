"""Create course materials, vector chunks, generated resources and scored attempts."""

from alembic import op


revision = "0003_materials_and_attempts"
down_revision = "0002_accounts_and_learning"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE knowledge_documents (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            document_key uuid NOT NULL DEFAULT gen_random_uuid(),
            version integer NOT NULL DEFAULT 1 CHECK (version > 0),
            subject_id uuid REFERENCES knowledge_subjects(id),
            owner_user_id uuid REFERENCES users(id),
            visibility text NOT NULL CHECK (visibility IN ('platform', 'private')),
            status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'indexing', 'published', 'archived', 'failed')),
            title text NOT NULL,
            file_location text NOT NULL,
            source text,
            license text,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (document_key, version),
            CHECK (visibility <> 'private' OR owner_user_id IS NOT NULL)
        );
        CREATE INDEX ix_knowledge_documents_catalog ON knowledge_documents (subject_id, visibility, status);
        CREATE INDEX ix_knowledge_documents_owner ON knowledge_documents (owner_user_id, status, created_at DESC);

        CREATE TABLE task_documents (
            task_id uuid NOT NULL REFERENCES learning_tasks(id),
            document_id uuid NOT NULL REFERENCES knowledge_documents(id),
            linked_at timestamptz NOT NULL DEFAULT now(),
            PRIMARY KEY (task_id, document_id)
        );
        CREATE INDEX ix_task_documents_document ON task_documents (document_id);

        CREATE TABLE knowledge_chunks (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            document_id uuid NOT NULL REFERENCES knowledge_documents(id),
            ordinal integer NOT NULL CHECK (ordinal >= 0),
            content text NOT NULL,
            source_location jsonb NOT NULL DEFAULT '{}' CHECK (jsonb_typeof(source_location) = 'object'),
            embedding_model text,
            embedding vector(1024),
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (document_id, ordinal),
            CHECK ((embedding IS NULL) = (embedding_model IS NULL))
        );
        CREATE INDEX ix_knowledge_chunks_embedding_model ON knowledge_chunks (embedding_model, document_id) WHERE embedding IS NOT NULL;

        CREATE TABLE generation_jobs (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            task_id uuid NOT NULL,
            profile_version integer,
            task_version integer NOT NULL CHECK (task_version > 0),
            status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'succeeded', 'partial', 'failed', 'cancelled')),
            idempotency_key text NOT NULL,
            task_snapshot jsonb NOT NULL CHECK (jsonb_typeof(task_snapshot) = 'object'),
            document_versions jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(document_versions) = 'array'),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (user_id, idempotency_key),
            UNIQUE (id, task_id, user_id),
            FOREIGN KEY (task_id, user_id) REFERENCES learning_tasks(id, user_id),
            FOREIGN KEY (user_id, profile_version) REFERENCES profile_versions(user_id, version)
        );
        CREATE INDEX ix_generation_jobs_user_status_time ON generation_jobs (user_id, status, created_at DESC);
        CREATE INDEX ix_generation_jobs_task_time ON generation_jobs (task_id, created_at DESC);

        CREATE TABLE generation_job_items (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            job_id uuid NOT NULL,
            task_id uuid NOT NULL,
            user_id uuid NOT NULL,
            resource_type text NOT NULL,
            status text NOT NULL DEFAULT 'queued' CHECK (status IN ('queued', 'running', 'succeeded', 'failed', 'cancelled')),
            attempt_count integer NOT NULL DEFAULT 0 CHECK (attempt_count >= 0),
            error_code text,
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (job_id, resource_type),
            UNIQUE (id, task_id, user_id),
            FOREIGN KEY (job_id, task_id, user_id) REFERENCES generation_jobs(id, task_id, user_id)
        );

        CREATE TABLE learning_resources (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            resource_key uuid NOT NULL DEFAULT gen_random_uuid(),
            version integer NOT NULL DEFAULT 1 CHECK (version > 0),
            task_id uuid NOT NULL,
            user_id uuid NOT NULL,
            job_item_id uuid,
            resource_type text NOT NULL,
            review_status text NOT NULL DEFAULT 'pending' CHECK (review_status IN ('pending', 'approved', 'rejected')),
            status text NOT NULL DEFAULT 'draft' CHECK (status IN ('draft', 'published', 'archived')),
            content jsonb NOT NULL,
            file_location text,
            created_at timestamptz NOT NULL DEFAULT now(),
            published_at timestamptz,
            UNIQUE (resource_key, version),
            UNIQUE (id, task_id, user_id),
            FOREIGN KEY (task_id, user_id) REFERENCES learning_tasks(id, user_id),
            FOREIGN KEY (job_item_id, task_id, user_id) REFERENCES generation_job_items(id, task_id, user_id),
            CHECK (status <> 'published' OR (review_status = 'approved' AND published_at IS NOT NULL))
        );
        CREATE INDEX ix_learning_resources_task_status ON learning_resources (task_id, status, created_at DESC);

        CREATE TABLE resource_citations (
            resource_id uuid NOT NULL REFERENCES learning_resources(id),
            chunk_id uuid NOT NULL REFERENCES knowledge_chunks(id),
            PRIMARY KEY (resource_id, chunk_id)
        );
        CREATE INDEX ix_resource_citations_chunk ON resource_citations (chunk_id);

        CREATE TABLE learning_attempts (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES users(id),
            task_id uuid,
            resource_id uuid,
            request_id uuid NOT NULL,
            answer_payload jsonb NOT NULL,
            score double precision,
            maximum_score double precision,
            skill_key text,
            error_tags jsonb NOT NULL DEFAULT '[]' CHECK (jsonb_typeof(error_tags) = 'array'),
            rubric_version text,
            assessment_axis text CHECK (assessment_axis IN ('concept_understanding', 'problem_solving', 'practical_application', 'transfer', 'retention')),
            first_independent_attempt boolean NOT NULL DEFAULT false,
            evaluated_at timestamptz,
            first_passed_at timestamptz,
            created_at timestamptz NOT NULL DEFAULT now(),
            UNIQUE (id, user_id),
            FOREIGN KEY (task_id, user_id) REFERENCES learning_tasks(id, user_id),
            FOREIGN KEY (resource_id, task_id, user_id) REFERENCES learning_resources(id, task_id, user_id),
            CHECK (resource_id IS NULL OR task_id IS NOT NULL),
            CHECK ((score IS NULL) = (maximum_score IS NULL)),
            CHECK (score IS NULL OR (score >= 0 AND score <= maximum_score AND maximum_score > 0 AND maximum_score < 'Infinity'::double precision)),
            CHECK (assessment_axis IS NULL OR (score IS NOT NULL AND evaluated_at IS NOT NULL AND skill_key IS NOT NULL AND rubric_version IS NOT NULL)),
            CHECK (assessment_axis IS DISTINCT FROM 'retention' OR first_passed_at IS NOT NULL)
        );
        CREATE UNIQUE INDEX uq_learning_attempts_task_request ON learning_attempts (task_id, request_id) WHERE task_id IS NOT NULL;
        CREATE UNIQUE INDEX uq_learning_attempts_standalone_request ON learning_attempts (user_id, request_id) WHERE task_id IS NULL;
        CREATE INDEX ix_learning_attempts_user_axis_time ON learning_attempts (user_id, assessment_axis, evaluated_at DESC);
        ALTER TABLE profile_evidence ADD CONSTRAINT fk_profile_evidence_attempt_owner
            FOREIGN KEY (attempt_id, user_id) REFERENCES learning_attempts(id, user_id);
    """)


def downgrade() -> None:
    op.execute("""
        ALTER TABLE profile_evidence DROP CONSTRAINT fk_profile_evidence_attempt_owner;
        DROP TABLE learning_attempts, resource_citations, learning_resources;
        DROP TABLE generation_job_items, generation_jobs, knowledge_chunks, task_documents, knowledge_documents;
    """)
