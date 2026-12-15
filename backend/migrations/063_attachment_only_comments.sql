-- Permit media-only comments while retaining the nonempty-content invariant.
ALTER TABLE mobster_post_comment
    DROP CONSTRAINT mobster_post_comment_check,
    ADD CONSTRAINT mobster_comment_has_content CHECK (
        state = 'removed' OR char_length(trim(body)) > 0 OR attachment_content_id IS NOT NULL
    );

-- The attachment FK uses ON DELETE SET NULL. Retire attachment-only comments
-- automatically when their last piece of content is physically deleted.
CREATE FUNCTION mobster_retire_empty_comment() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF OLD.attachment_content_id IS NOT NULL AND NEW.attachment_content_id IS NULL
       AND char_length(trim(NEW.body)) = 0 THEN
        NEW.state := 'removed';
    END IF;
    RETURN NEW;
END;
$$;

CREATE TRIGGER mobster_retire_empty_comment_trigger
    BEFORE UPDATE OF attachment_content_id ON mobster_post_comment
    FOR EACH ROW EXECUTE FUNCTION mobster_retire_empty_comment();
