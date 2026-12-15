-- Native-room Pulse v2. Private transient state, never a recommendation signal.
CREATE TABLE mobster_pulse_moment (
    moment_id uuid PRIMARY KEY,
    room_id uuid NOT NULL REFERENCES native_live_room(room_id) ON DELETE CASCADE,
    initiator_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    started_at timestamptz NOT NULL DEFAULT statement_timestamp(),
    hard_expires_at timestamptz NOT NULL,
    CHECK (hard_expires_at=started_at+interval '90 seconds')
);
CREATE INDEX mobster_pulse_room_recent ON mobster_pulse_moment(room_id,started_at DESC);
CREATE INDEX mobster_pulse_expiry ON mobster_pulse_moment(hard_expires_at);
CREATE TABLE mobster_pulse_participant (
    moment_id uuid NOT NULL REFERENCES mobster_pulse_moment(moment_id) ON DELETE CASCADE,
    account_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    expression text CHECK (expression IN ('excited','amused','surprised','curious','confused','appreciative','disagreeing','frustrated')),
    activity_at timestamptz NOT NULL,
    PRIMARY KEY(moment_id,account_id)
);
CREATE INDEX mobster_pulse_activity ON mobster_pulse_participant(moment_id,activity_at DESC);
CREATE TABLE mobster_pulse_rate (
    room_id uuid NOT NULL REFERENCES native_live_room(room_id) ON DELETE CASCADE,
    account_id uuid NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    last_action_at timestamptz NOT NULL,
    PRIMARY KEY(room_id,account_id)
);
CREATE INDEX mobster_pulse_rate_expiry ON mobster_pulse_rate(last_action_at);
CREATE TABLE mobster_pulse_room_pause (
    room_id uuid PRIMARY KEY REFERENCES native_live_room(room_id) ON DELETE CASCADE,
    paused boolean NOT NULL DEFAULT false
);
