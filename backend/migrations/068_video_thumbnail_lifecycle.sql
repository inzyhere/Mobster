-- Keep a durable reservation even when its source is physically deleted.
-- Every possible remote write is charged at its maximum until reconciled.
ALTER TABLE mobster_video_thumbnail
    ADD COLUMN owner_id uuid,
    ADD COLUMN reserved_bytes bigint NOT NULL DEFAULT 262144 CHECK (reserved_bytes BETWEEN 0 AND 262144),
    ADD COLUMN stale_since timestamptz;
UPDATE mobster_video_thumbnail t SET owner_id=c.creator_account_id
    FROM content_item c WHERE c.content_id=t.content_id;
ALTER TABLE mobster_video_thumbnail ALTER COLUMN owner_id SET NOT NULL,
    DROP CONSTRAINT mobster_video_thumbnail_content_id_fkey,
    ADD CONSTRAINT mobster_video_thumbnail_ready_reserved
        CHECK (state <> 'ready' OR reserved_bytes > 0);
CREATE INDEX mobster_video_thumbnail_owner ON mobster_video_thumbnail(owner_id) WHERE reserved_bytes > 0;
CREATE INDEX mobster_video_thumbnail_stale ON mobster_video_thumbnail(stale_since) WHERE reserved_bytes > 0;
