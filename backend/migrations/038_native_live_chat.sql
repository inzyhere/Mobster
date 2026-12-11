CREATE TABLE native_live_chat_message (
    message_id UUID PRIMARY KEY,
    room_id UUID NOT NULL REFERENCES native_live_room(room_id) ON DELETE CASCADE,
    author_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    body TEXT NOT NULL CHECK (char_length(body)<=300),
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','approved','removed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    CHECK (state='removed' OR char_length(trim(body))>0)
);
CREATE INDEX native_live_chat_room_idx ON native_live_chat_message(room_id,created_at DESC,message_id DESC)
    WHERE state<>'removed';
CREATE INDEX native_live_chat_author_idx ON native_live_chat_message(author_id,created_at DESC);
CREATE INDEX native_live_chat_pending_idx ON native_live_chat_message(room_id,created_at,message_id)
    WHERE state='pending';
CREATE TABLE native_live_chat_review (
    review_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    message_id UUID NOT NULL REFERENCES native_live_chat_message(message_id) ON DELETE CASCADE,
    reviewer_id UUID NOT NULL REFERENCES fluxhub_account(account_id),
    decision TEXT NOT NULL CHECK (decision IN ('approved','removed')),
    reviewed_at TIMESTAMPTZ NOT NULL DEFAULT now()
);
