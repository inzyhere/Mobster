-- Track the retry grace period and the time an attachment becomes detached.
ALTER TABLE mobster_comment_media ADD COLUMN touched_at timestamptz NOT NULL DEFAULT now();
CREATE INDEX mobster_comment_media_cleanup ON mobster_comment_media(touched_at,media_id);
CREATE FUNCTION mobster_touch_detached_comment_media() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        IF OLD.gallery_attachment_id IS NOT NULL THEN
            UPDATE mobster_comment_media SET touched_at=clock_timestamp()
                WHERE media_id=OLD.gallery_attachment_id;
        END IF;
        RETURN OLD;
    END IF;
    IF OLD.gallery_attachment_id IS NOT NULL AND
       (NEW.gallery_attachment_id IS DISTINCT FROM OLD.gallery_attachment_id
        OR (NEW.state='removed' AND OLD.state<>'removed')) THEN
        UPDATE mobster_comment_media SET touched_at=clock_timestamp()
            WHERE media_id=OLD.gallery_attachment_id;
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_touch_detached_comment_media_trigger
    AFTER UPDATE OF gallery_attachment_id,state OR DELETE ON mobster_post_comment
    FOR EACH ROW EXECUTE FUNCTION mobster_touch_detached_comment_media();
