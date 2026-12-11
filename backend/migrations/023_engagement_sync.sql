-- Optional private recommendation snapshot, not a shared training dataset.
-- Keep a revision tombstone on opt-out to reject stale writes after re-enabling.
CREATE TABLE mobster_engagement_sync (
    account_id UUID PRIMARY KEY REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    enabled BOOLEAN NOT NULL DEFAULT false,
    revision BIGINT NOT NULL DEFAULT 0 CHECK (revision >= 0),
    events JSONB NOT NULL DEFAULT '[]'::jsonb,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (jsonb_typeof(events) = 'array'),
    CHECK (jsonb_array_length(events) <= 200),
    CHECK (octet_length(events::text) <= 49152),
    CHECK (enabled OR events = '[]'::jsonb)
);
