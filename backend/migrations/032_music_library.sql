-- Account-owned music history projection, separate from raw recommendation events.
CREATE TABLE music_recent_track (
    account_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    content_id UUID NOT NULL REFERENCES content_item(content_id) ON DELETE CASCADE,
    last_played_at TIMESTAMPTZ NOT NULL,
    PRIMARY KEY (account_id, content_id)
);
CREATE INDEX music_recent_track_page_idx ON music_recent_track (account_id, last_played_at DESC, content_id DESC);
CREATE INDEX music_active_feedback_page_idx ON feed_item_feedback (account_id, feedback_type, last_event_at DESC, content_id DESC)
    WHERE is_active AND feedback_type IN ('save','like');
