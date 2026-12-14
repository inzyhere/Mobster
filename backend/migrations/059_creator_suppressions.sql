-- Explicit account preference, independent of optional watch-history synchronization.
CREATE TABLE mobster_creator_suppression (
    account_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    creator_key TEXT NOT NULL CHECK (length(creator_key) BETWEEN 3 AND 281),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (account_id, creator_key)
);
