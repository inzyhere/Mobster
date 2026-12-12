CREATE TABLE mobster_content_report (
    report_id UUID PRIMARY KEY,
    reporter_id UUID NOT NULL REFERENCES fluxhub_account(account_id) ON DELETE CASCADE,
    post_id UUID NOT NULL REFERENCES social_post(post_id) ON DELETE CASCADE,
    comment_id UUID REFERENCES mobster_post_comment(comment_id) ON DELETE CASCADE,
    reason TEXT NOT NULL CHECK (reason IN ('spam','harassment','sexual_content','violence','rights','other')),
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','dismissed','removed')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    reviewer_id UUID REFERENCES fluxhub_account(account_id),
    reviewed_at TIMESTAMPTZ,
    CHECK ((state = 'pending' AND reviewer_id IS NULL AND reviewed_at IS NULL)
        OR (state <> 'pending' AND reviewer_id IS NOT NULL AND reviewed_at IS NOT NULL))
);
CREATE UNIQUE INDEX mobster_report_post_once ON mobster_content_report(reporter_id,post_id)
    WHERE comment_id IS NULL;
CREATE UNIQUE INDEX mobster_report_comment_once ON mobster_content_report(reporter_id,comment_id)
    WHERE comment_id IS NOT NULL;
CREATE INDEX mobster_report_pending_idx ON mobster_content_report(created_at,report_id)
    WHERE state = 'pending';
