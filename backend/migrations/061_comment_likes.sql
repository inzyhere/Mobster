-- One durable, idempotent reaction per account and comment.
CREATE TABLE mobster_comment_like (
    comment_id uuid NOT NULL REFERENCES mobster_post_comment(comment_id) ON DELETE CASCADE,
    account_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    created_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (comment_id, account_id)
);
CREATE INDEX mobster_comment_like_account ON mobster_comment_like(account_id);
