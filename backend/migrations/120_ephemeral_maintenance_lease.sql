-- A single durable bounded maintenance lease, separate from feature admission.
CREATE TABLE mobster_ephemeral_maintenance (
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 lease_id uuid,
 next_attempt_at timestamptz NOT NULL DEFAULT now(),
 last_started_at timestamptz,
 last_completed_at timestamptz,
 last_success boolean
);
INSERT INTO mobster_ephemeral_maintenance(singleton) VALUES(true);
