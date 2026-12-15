-- A common target for native content and Mobster-owned external discussions.
CREATE TABLE mobster_discussion_target (
    target_id uuid PRIMARY KEY,
    native_content_id uuid UNIQUE REFERENCES content_item(content_id) ON DELETE CASCADE,
    external_key text UNIQUE,
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((native_content_id = target_id AND external_key IS NULL AND native_content_id IS NOT NULL)
        OR (native_content_id IS NULL AND external_key IS NOT NULL))
);
INSERT INTO mobster_discussion_target(target_id,native_content_id)
    SELECT content_id,content_id FROM content_item;
CREATE FUNCTION mobster_register_native_discussion() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO mobster_discussion_target(target_id,native_content_id)
        VALUES (NEW.content_id,NEW.content_id);
    RETURN NEW;
END;
$$;
CREATE TRIGGER mobster_register_native_discussion_trigger
    AFTER INSERT ON content_item FOR EACH ROW EXECUTE FUNCTION mobster_register_native_discussion();

ALTER TABLE mobster_post_comment DROP CONSTRAINT mobster_post_comment_post_id_fkey,
    ADD FOREIGN KEY (post_id) REFERENCES mobster_discussion_target(target_id) ON DELETE CASCADE;
ALTER TABLE mobster_content_report DROP CONSTRAINT mobster_content_report_post_id_fkey,
    ADD FOREIGN KEY (post_id) REFERENCES mobster_discussion_target(target_id) ON DELETE CASCADE;
