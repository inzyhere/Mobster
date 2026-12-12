-- Keep reservations until expired/rejected staging bytes are deleted.
ALTER TABLE fluxhub_upload_session ADD COLUMN staging_cleaned_at TIMESTAMPTZ;
CREATE INDEX fluxhub_upload_uncleaned_owner_idx
    ON fluxhub_upload_session(creator_account_id) INCLUDE(expected_size_bytes)
    WHERE staging_cleaned_at IS NULL;
CREATE INDEX fluxhub_upload_cleanup_ready_idx
    ON fluxhub_upload_session(expires_at, upload_id)
    WHERE staging_cleaned_at IS NULL AND content_id IS NULL
      AND state IN ('created','uploading','uploaded','verification_pending','rejected','expired','aborted');
