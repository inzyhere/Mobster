-- Keep the existing discovery migration immutable. Ingest reports must be monotonic.
ALTER TABLE native_live_room ADD COLUMN last_ingest_sequence BIGINT NOT NULL DEFAULT 0
    CHECK (last_ingest_sequence >= 0);
ALTER TABLE native_live_room ADD COLUMN last_ingest_action TEXT
    CHECK (last_ingest_action IN ('start','heartbeat','end'));
ALTER TABLE native_live_room ADD COLUMN last_ingest_observed_at TIMESTAMPTZ;
ALTER TABLE native_live_room ADD CONSTRAINT native_live_ingest_receipt_check CHECK (
    (last_ingest_sequence = 0 AND last_ingest_action IS NULL AND last_ingest_observed_at IS NULL)
    OR (last_ingest_sequence > 0 AND last_ingest_action IS NOT NULL AND last_ingest_observed_at IS NOT NULL));
CREATE UNIQUE INDEX native_live_one_open_room_per_content_idx ON native_live_room(content_id)
    WHERE room_state IN ('scheduled','broadcasting');
