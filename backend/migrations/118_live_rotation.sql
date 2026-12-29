-- One reserved media slot. A UUID is prepared before its owner creates a room.
-- Never rotate an assigned room until the trusted media edge acknowledges cleanup.
CREATE TABLE mobster_live_rotation_slot(
 singleton boolean PRIMARY KEY DEFAULT true CHECK(singleton),
 room_id uuid UNIQUE,
 edge_id uuid,
 ready_at timestamptz,
 seen_at timestamptz,
 prepared_at timestamptz,
 cleaned_at timestamptz,
 CHECK ((room_id IS NULL AND edge_id IS NULL AND ready_at IS NULL AND seen_at IS NULL AND prepared_at IS NULL AND cleaned_at IS NULL)
 OR (room_id IS NOT NULL AND edge_id IS NOT NULL AND seen_at IS NOT NULL AND prepared_at IS NOT NULL))
);
INSERT INTO mobster_live_rotation_slot(singleton) VALUES(true);
-- Immutable conservative worst-case reservations, month counted in UTC.
CREATE TABLE mobster_live_rotation_reservation(
 room_id uuid PRIMARY KEY, -- no account/media FK: retain only budget receipt after erasure
 month_start date NOT NULL CHECK(EXTRACT(day FROM month_start)=1),
 reserved_bytes bigint NOT NULL CHECK(reserved_bytes=436207616),
 reserved_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX mobster_live_rotation_month_idx ON mobster_live_rotation_reservation(month_start);
