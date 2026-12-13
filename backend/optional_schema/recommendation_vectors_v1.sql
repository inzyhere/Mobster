-- Optional ANN rehearsal schema. Not part of migrations 001–040.
-- Apply only on an approved database branch after verifying pgvector support.
BEGIN;
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS mobster_content_vector_v1 (
    content_id UUID PRIMARY KEY REFERENCES content_item(content_id) ON DELETE CASCADE,
    source_updated_at TIMESTAMPTZ NOT NULL,
    embedding vector(128) NOT NULL,
    indexed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS mobster_content_vector_v1_hnsw
    ON mobster_content_vector_v1 USING hnsw (embedding vector_cosine_ops);

COMMIT;
