CREATE TABLE mobster_post_comment (
    comment_id UUID PRIMARY KEY,
    post_id UUID NOT NULL REFERENCES social_post(post_id) ON DELETE CASCADE,
    author_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    body TEXT NOT NULL CHECK (char_length(body) <= 2000),
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','approved','removed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (state = 'removed' OR char_length(trim(body)) > 0)
);
CREATE INDEX mobster_comment_post_idx ON mobster_post_comment(post_id, created_at DESC, comment_id DESC)
    WHERE state <> 'removed';
CREATE INDEX mobster_comment_pending_idx ON mobster_post_comment(created_at, comment_id)
    WHERE state = 'pending';
CREATE TABLE mobster_comment_review (
    comment_id UUID PRIMARY KEY REFERENCES mobster_post_comment(comment_id) ON DELETE CASCADE,
    reviewer_id UUID NOT NULL REFERENCES fluxhub_account(account_id),
    decision TEXT NOT NULL CHECK (decision IN ('approved','removed')),
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
ALTER TABLE mobster_notification DROP CONSTRAINT mobster_notification_kind_check,
    ADD CONSTRAINT mobster_notification_kind_check CHECK (
        (kind = 'new_follower' AND post_id IS NULL)
        OR (kind IN ('post_like','post_comment') AND post_id IS NOT NULL));
