-- Explicitly opted-in search history, isolated by verified account.
CREATE TABLE mobster_video_search_history_settings (
    account_id UUID PRIMARY KEY REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    enabled BOOLEAN NOT NULL DEFAULT FALSE
);
CREATE TABLE mobster_video_search_history (
    account_id UUID NOT NULL REFERENCES mobster_video_search_history_settings(account_id) ON DELETE CASCADE,
    query_key CHAR(64) NOT NULL,
    query_text TEXT NOT NULL CHECK (length(query_text) BETWEEN 1 AND 512),
    searched_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    PRIMARY KEY(account_id,query_key)
);
CREATE INDEX mobster_video_search_history_recent_idx
    ON mobster_video_search_history(account_id,searched_at DESC,query_key);
