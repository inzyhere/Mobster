CREATE TABLE native_live_chat_report (
    report_id UUID PRIMARY KEY,
    message_id UUID NOT NULL REFERENCES native_live_chat_message(message_id) ON DELETE CASCADE,
    reporter_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    reason TEXT NOT NULL CHECK (reason IN ('spam','harassment','sexual_content','violence','other')),
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','dismissed','removed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    reviewer_id UUID REFERENCES fluxhub_account(account_id),
    reviewed_at TIMESTAMPTZ,
    UNIQUE (reporter_id,message_id),
    CHECK ((state='pending' AND reviewer_id IS NULL AND reviewed_at IS NULL)
        OR (state<>'pending' AND reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL))
);
CREATE INDEX native_live_chat_report_pending_idx ON native_live_chat_report(created_at,report_id) WHERE state='pending';
CREATE INDEX native_live_chat_report_sender_idx ON native_live_chat_report(reporter_id,created_at);
CREATE INDEX native_live_chat_report_message_idx ON native_live_chat_report(message_id);
CREATE INDEX native_live_chat_retention_idx ON native_live_chat_message(created_at,message_id);
