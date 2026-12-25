-- 090–095 reserved by the parallel search migration series.
-- Provider references are not media copies or cached search results.
ALTER TABLE mobster_post_comment
    ADD COLUMN external_gif_provider text,
    ADD COLUMN external_gif_key text,
    ADD CONSTRAINT mobster_comment_external_gif_valid CHECK (
        (external_gif_provider IS NULL AND external_gif_key IS NULL)
        OR (
            external_gif_provider IS NOT NULL AND external_gif_provider IN ('klipy', 'gifs_so')
            AND external_gif_key IS NOT NULL AND external_gif_key ~ '^[A-Za-z0-9_-]{1,180}$'
            AND attachment_content_id IS NULL AND gallery_attachment_id IS NULL
            AND state <> 'removed'
        )
    );

ALTER TABLE mobster_post_comment
    DROP CONSTRAINT mobster_comment_has_content,
    ADD CONSTRAINT mobster_comment_has_content CHECK (
        state = 'removed' OR char_length(trim(body)) > 0
        OR attachment_content_id IS NOT NULL OR gallery_attachment_id IS NOT NULL
        OR external_gif_key IS NOT NULL
    );

CREATE INDEX mobster_comment_recent_external_gif
    ON mobster_post_comment (author_id, external_gif_provider, created_at DESC, comment_id DESC)
    WHERE external_gif_key IS NOT NULL AND state IN ('approved','pending');
