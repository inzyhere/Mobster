-- Keep the first image in the original column for older clients.
ALTER TABLE social_post ADD COLUMN extra_image_ids uuid[] NOT NULL DEFAULT '{}',
    ADD CONSTRAINT social_gallery_size CHECK (cardinality(extra_image_ids) = 0 OR
        (post_type = 'image' AND visibility = 'public' AND cardinality(extra_image_ids) <= 9));
CREATE INDEX social_primary_asset ON social_post(attachment_content_id)
    WHERE visibility = 'public' AND publication_state = 'published';
CREATE INDEX social_extra_assets ON social_post USING gin(extra_image_ids)
    WHERE cardinality(extra_image_ids) > 0;

ALTER TABLE mobster_post_comment
    DROP CONSTRAINT mobster_post_comment_post_id_fkey,
    ADD FOREIGN KEY (post_id) REFERENCES content_item(content_id) ON DELETE CASCADE,
    ADD COLUMN parent_id uuid REFERENCES mobster_post_comment(comment_id) ON DELETE CASCADE;
CREATE INDEX mobster_comment_thread ON mobster_post_comment
    (post_id, parent_id, created_at DESC, comment_id DESC) WHERE state <> 'removed';
ALTER TABLE mobster_notification
    DROP CONSTRAINT mobster_notification_post_id_fkey,
    ADD FOREIGN KEY (post_id) REFERENCES content_item(content_id) ON DELETE CASCADE;
