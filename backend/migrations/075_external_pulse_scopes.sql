-- Share native Pulse semantics across verified external streams without
-- manufacturing native broadcast rooms or importing legacy Firebase data.
CREATE TABLE mobster_pulse_scope (
    scope_id uuid PRIMARY KEY,
    native_room_id uuid UNIQUE REFERENCES native_live_room(room_id) ON DELETE CASCADE,
    external_key text UNIQUE CHECK (external_key ~ '^live_[0-9a-f]{64}$'),
    CHECK ((native_room_id IS NOT NULL) <> (external_key IS NOT NULL)),
    CHECK (native_room_id IS NULL OR native_room_id=scope_id)
);
INSERT INTO mobster_pulse_scope(scope_id,native_room_id)
SELECT room_id,room_id FROM native_live_room
WHERE room_id IN (SELECT room_id FROM mobster_pulse_moment UNION SELECT room_id FROM mobster_pulse_rate);
ALTER TABLE mobster_pulse_moment DROP CONSTRAINT mobster_pulse_moment_room_id_fkey;
ALTER TABLE mobster_pulse_moment ADD FOREIGN KEY(room_id) REFERENCES mobster_pulse_scope(scope_id) ON DELETE CASCADE;
ALTER TABLE mobster_pulse_rate DROP CONSTRAINT mobster_pulse_rate_room_id_fkey;
ALTER TABLE mobster_pulse_rate ADD FOREIGN KEY(room_id) REFERENCES mobster_pulse_scope(scope_id) ON DELETE CASCADE;
CREATE TABLE mobster_pulse_live_check (
    stream_key text PRIMARY KEY CHECK (stream_key ~ '^live_[0-9a-f]{64}$'),
    status text NOT NULL CHECK (status IN ('live','upcoming','ended','unavailable','unverifiable')),
    expires_at timestamptz NOT NULL
);
CREATE INDEX mobster_pulse_live_check_expiry ON mobster_pulse_live_check(expires_at);
CREATE TABLE mobster_pulse_provider_budget (
    provider text NOT NULL CHECK (provider IN ('youtube','peertube')),
    utc_day date NOT NULL,
    checks integer NOT NULL CHECK (checks>0),
    PRIMARY KEY(provider,utc_day)
);
