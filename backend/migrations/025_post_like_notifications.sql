-- Reuse feed_item_feedback for post reactions; index active like counts.
CREATE INDEX feed_item_feedback_active_likes_idx
    ON feed_item_feedback (content_id, account_id)
    WHERE feedback_type = 'like' AND is_active;

ALTER TABLE mobster_notification
    ADD COLUMN post_id UUID REFERENCES social_post(post_id) ON DELETE CASCADE,
    DROP CONSTRAINT mobster_notification_kind_check,
    DROP CONSTRAINT mobster_notification_recipient_id_actor_id_kind_key,
    ADD CONSTRAINT mobster_notification_kind_check
        CHECK ((kind = 'new_follower' AND post_id IS NULL)
            OR (kind = 'post_like' AND post_id IS NOT NULL));

CREATE UNIQUE INDEX mobster_notification_follower_unique
    ON mobster_notification (recipient_id, actor_id, kind)
    WHERE post_id IS NULL;
CREATE UNIQUE INDEX mobster_notification_post_unique
    ON mobster_notification (recipient_id, actor_id, kind, post_id)
    WHERE post_id IS NOT NULL;
