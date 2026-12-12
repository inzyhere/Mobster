-- One revocable credential per room, account and purpose; plaintext never stored.
CREATE TABLE native_live_grant (
    room_id UUID NOT NULL REFERENCES native_live_room(room_id) ON DELETE CASCADE,
    account_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    purpose TEXT NOT NULL CHECK (purpose IN ('publish','view')),
    token_sha256 BYTEA NOT NULL UNIQUE CHECK (octet_length(token_sha256)=32),
    issued_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    expires_at TIMESTAMPTZ NOT NULL,
    revoked_at TIMESTAMPTZ,
    PRIMARY KEY (room_id, account_id, purpose),
    CHECK (expires_at > issued_at)
);
CREATE INDEX native_live_grant_expiry_idx ON native_live_grant(expires_at);
