-- A bounded, metadata-free creator poster is published atomically with the video.
CREATE TABLE mobster_custom_video_thumbnail (
    content_id uuid PRIMARY KEY REFERENCES content_item(content_id) ON DELETE CASCADE,
    owner_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    jpeg_bytes bytea NOT NULL CHECK (octet_length(jpeg_bytes) BETWEEN 1 AND 49152)
);

CREATE INDEX mobster_custom_video_thumbnail_owner_idx
    ON mobster_custom_video_thumbnail(owner_id);

-- Soft-deleted/withdrawn videos must not retain separately stored image bytes.
CREATE FUNCTION mobster_discard_custom_thumbnail() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.deleted_at IS NOT NULL OR NEW.publication_state = 'removed' THEN
        DELETE FROM mobster_custom_video_thumbnail WHERE content_id = NEW.content_id;
    END IF;
    RETURN NEW;
END
$$;
CREATE TRIGGER mobster_discard_custom_thumbnail
    AFTER UPDATE OF deleted_at, publication_state ON content_item
    FOR EACH ROW EXECUTE FUNCTION mobster_discard_custom_thumbnail();
