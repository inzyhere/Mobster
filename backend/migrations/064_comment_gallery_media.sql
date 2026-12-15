-- Dedicated comment media is not a content_item and cannot enter catalogue feeds.
CREATE TABLE mobster_comment_media (
    media_id uuid PRIMARY KEY,
    author_id uuid NOT NULL REFERENCES fluxhub_account(account_id),
    post_id uuid NOT NULL REFERENCES content_item(content_id) ON DELETE CASCADE,
    request_sha256 char(64) NOT NULL,
    normalized_sha256 char(64) NOT NULL,
    mime_type text NOT NULL CHECK (mime_type IN ('image/jpeg','image/png','image/webp','image/gif')),
    size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 5242880),
    storage_key text NOT NULL UNIQUE,
    object_version text,
    created_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX mobster_comment_media_owner ON mobster_comment_media(author_id);
ALTER TABLE mobster_post_comment
    ADD COLUMN gallery_attachment_id uuid REFERENCES mobster_comment_media(media_id),
    DROP CONSTRAINT mobster_comment_has_content,
    ADD CONSTRAINT mobster_comment_has_content CHECK (
        state = 'removed' OR char_length(trim(body)) > 0
        OR attachment_content_id IS NOT NULL OR gallery_attachment_id IS NOT NULL
    ),
    ADD CONSTRAINT mobster_comment_one_attachment CHECK (
        gallery_attachment_id IS NULL OR
        (gallery_attachment_id = comment_id AND attachment_content_id IS NULL)
    );
