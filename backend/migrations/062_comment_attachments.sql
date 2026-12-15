-- Attach a verified catalogue image to a native comment.
ALTER TABLE mobster_post_comment
    ADD COLUMN attachment_content_id uuid REFERENCES content_item(content_id) ON DELETE SET NULL;
CREATE INDEX mobster_comment_attachment ON mobster_post_comment(attachment_content_id)
    WHERE attachment_content_id IS NOT NULL;
