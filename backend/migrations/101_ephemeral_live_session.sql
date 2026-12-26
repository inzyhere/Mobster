-- A live camera session is metadata only, not an uploaded catalogue asset.
ALTER TABLE content_item DROP CONSTRAINT content_item_source_type_check;
ALTER TABLE content_item ADD CONSTRAINT content_item_source_type_check
    CHECK (source_type IN ('social_post','catalogue_asset','live_session'));
ALTER TABLE content_item ADD CONSTRAINT content_live_session_no_archive
    CHECK (source_type <> 'live_session' OR
      (media_type='video' AND visibility='private' AND publication_state IN ('draft','removed')
       AND published_at IS NULL AND NOT has_thumbnail AND availability_state IN ('unavailable','deleted')));

-- Existing room transition remains authoritative; remove replay eligibility and all leases atomically.
CREATE FUNCTION mobster_terminal_ephemeral_live() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.room_state IN ('ended','cancelled') THEN
        UPDATE content_item SET publication_state='removed',availability_state='deleted',
            deleted_at=COALESCE(deleted_at,now()),updated_at=now()
        WHERE content_id=NEW.content_id AND source_type='live_session';
        IF FOUND THEN
            UPDATE native_live_grant SET revoked_at=now()
            WHERE room_id=NEW.room_id AND revoked_at IS NULL;
        END IF;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_terminal_ephemeral_live
AFTER UPDATE OF room_state ON native_live_room
FOR EACH ROW EXECUTE FUNCTION mobster_terminal_ephemeral_live();
