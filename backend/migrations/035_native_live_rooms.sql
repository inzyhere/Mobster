-- Native Live discovery metadata. Only a trusted control-plane writer may
-- populate/update this table; no client-facing mutation or stream grant is provided.
CREATE TABLE native_live_room (
    room_id UUID PRIMARY KEY,
    content_id UUID NOT NULL REFERENCES content_item(content_id) ON DELETE CASCADE,
    scheduled_start TIMESTAMPTZ NOT NULL,
    scheduled_end TIMESTAMPTZ NOT NULL,
    room_state TEXT NOT NULL DEFAULT 'scheduled'
        CHECK (room_state IN ('scheduled','broadcasting','ended','cancelled')),
    started_at TIMESTAMPTZ,
    heartbeat_at TIMESTAMPTZ,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (scheduled_end > scheduled_start AND scheduled_end <= scheduled_start + interval '24 hours'),
    CHECK (room_state <> 'broadcasting' OR (started_at IS NOT NULL AND heartbeat_at IS NOT NULL AND heartbeat_at >= started_at))
);
CREATE INDEX native_live_room_discovery_idx ON native_live_room (created_at DESC, room_id DESC)
    WHERE room_state IN ('scheduled','broadcasting');
CREATE INDEX native_live_room_content_idx ON native_live_room (content_id);
