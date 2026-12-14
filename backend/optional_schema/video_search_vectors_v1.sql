-- Optional rehearsal-only extension: not a required schema migration.
BEGIN;
CREATE EXTENSION IF NOT EXISTS vector;
CREATE TABLE IF NOT EXISTS mobster_video_search_vector_v1 (
    canonical_key TEXT PRIMARY KEY REFERENCES mobster_video_search_document(canonical_key) ON DELETE CASCADE,
    source_title TEXT NOT NULL CHECK (length(source_title) BETWEEN 1 AND 300),
    embedding vector(128) NOT NULL,
    indexed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS mobster_video_search_vector_v1_hnsw
    ON mobster_video_search_vector_v1 USING hnsw (embedding vector_cosine_ops);
COMMIT;
