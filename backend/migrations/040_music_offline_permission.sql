-- Explicit listener offline distribution permission, independent of streaming.
BEGIN;
CREATE TABLE music_offline_permission (
    permission_id UUID PRIMARY KEY,
    content_id UUID NOT NULL REFERENCES content_item(content_id) ON DELETE CASCADE,
    creator_account_id UUID NOT NULL REFERENCES fluxhub_account(account_id),
    rights_declaration_id UUID NOT NULL REFERENCES content_asset_rights_declaration(declaration_id),
    object_sha256 CHAR(64) NOT NULL CHECK (object_sha256 ~ '^[0-9a-f]{64}$'),
    evidence TEXT NOT NULL CHECK (length(evidence) BETWEEN 1 AND 2000),
    state TEXT NOT NULL DEFAULT 'pending' CHECK (state IN ('pending','approved','rejected','revoked')),
    requested_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    reviewed_at TIMESTAMPTZ,
    reviewer_id UUID REFERENCES fluxhub_account(account_id),
    review_note TEXT NOT NULL DEFAULT '' CHECK (length(review_note) <= 2000),
    revoked_at TIMESTAMPTZ,
    revoked_by UUID REFERENCES fluxhub_account(account_id),
    CHECK ((reviewed_at IS NULL) = (reviewer_id IS NULL)),
    CHECK (reviewer_id IS NULL OR reviewer_id <> creator_account_id),
    CHECK (state NOT IN ('approved','rejected') OR reviewer_id IS NOT NULL),
    CHECK ((state = 'revoked') = (revoked_at IS NOT NULL AND revoked_by IS NOT NULL))
);
CREATE UNIQUE INDEX music_offline_permission_active_idx
    ON music_offline_permission(content_id) WHERE state IN ('pending','approved');
COMMIT;
