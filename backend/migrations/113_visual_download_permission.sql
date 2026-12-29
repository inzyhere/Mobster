-- Creator opt-in is bound to the exact verified original, not a public playback URL.
CREATE TABLE mobster_visual_download_permission (
    content_id uuid PRIMARY KEY REFERENCES content_item ON DELETE CASCADE,
    creator_account_id uuid NOT NULL REFERENCES fluxhub_account ON DELETE CASCADE,
    object_sha256 text NOT NULL CHECK(object_sha256 ~ '^[0-9a-f]{64}$'),
    granted_at timestamptz NOT NULL DEFAULT now()
);
