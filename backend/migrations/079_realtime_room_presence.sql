-- Short-lived presence of authorized connected Mobster accounts.
-- Not provider viewer totals, playback attestation or persistent history.
CREATE TABLE mobster_realtime_room_presence (
    room_id uuid NOT NULL REFERENCES native_live_room(room_id) ON DELETE CASCADE,
    account_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    expires_at timestamptz NOT NULL,
    PRIMARY KEY(room_id,account_id)
);
CREATE INDEX mobster_realtime_room_presence_expiry ON mobster_realtime_room_presence(expires_at);
