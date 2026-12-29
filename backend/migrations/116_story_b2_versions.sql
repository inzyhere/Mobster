-- Store immutable version IDs, never presign URLs, and reserve irreversible
-- provider operations in an independent transaction before dispatch.
ALTER TABLE mobster_story_upload ADD COLUMN provider_version text
    CHECK(provider_version IS NULL OR length(provider_version) BETWEEN 1 AND 1024);
ALTER TABLE mobster_story_upload ADD COLUMN provider_first_empty_at timestamptz;
ALTER TABLE mobster_story_upload_part ADD COLUMN provider_version text
    CHECK(provider_version IS NULL OR length(provider_version) BETWEEN 1 AND 1024);
CREATE TABLE mobster_story_b2_daily_usage (
 resource text NOT NULL, period date NOT NULL,
 used bigint NOT NULL CHECK(used>=0), PRIMARY KEY(resource,period)
);
-- Deliberately no FK: an independent commit must not wait for the upload
-- transaction's row lock. The existing upload row is created before writes.
CREATE TABLE mobster_story_b2_write_attempt (
 upload_id uuid NOT NULL, object_part text NOT NULL CHECK(length(object_part)<=10),
 attempts smallint NOT NULL CHECK(attempts BETWEEN 1 AND 3),
 last_attempt_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(upload_id,object_part)
);
