-- Private native activity inbox. No device tokens or push service.
CREATE TABLE mobster_notification (
    notification_id UUID PRIMARY KEY,
    recipient_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    actor_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('new_follower')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    read_at TIMESTAMPTZ,
    dismissed_at TIMESTAMPTZ,
    CHECK (recipient_id <> actor_id),
    UNIQUE (recipient_id, actor_id, kind)
);
CREATE INDEX mobster_notification_inbox_idx
    ON mobster_notification(recipient_id, created_at DESC, notification_id DESC)
    WHERE dismissed_at IS NULL;
