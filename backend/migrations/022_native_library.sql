-- Private, account-scoped library; independent of Firebase and ranked-feed IDs.
CREATE TABLE mobster_library_entry (
    account_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    kind TEXT NOT NULL CHECK (kind IN ('saved', 'liked', 'disliked', 'history')),
    url_hash BYTEA NOT NULL CHECK (octet_length(url_hash) = 32),
    url TEXT NOT NULL CHECK (char_length(url) BETWEEN 1 AND 2048),
    title TEXT NOT NULL CHECK (char_length(title) <= 300),
    thumbnail TEXT NOT NULL DEFAULT '' CHECK (char_length(thumbnail) <= 2048),
    uploader TEXT NOT NULL DEFAULT '' CHECK (char_length(uploader) <= 200),
    platform TEXT NOT NULL DEFAULT 'Video' CHECK (char_length(platform) <= 80),
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY (account_id, kind, url_hash)
);

CREATE INDEX mobster_library_recent_idx
    ON mobster_library_entry (account_id, kind, recorded_at DESC, url_hash DESC);
