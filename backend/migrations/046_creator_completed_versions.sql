-- Record the exact provider version returned by multipart completion.
-- A missing version is never eligible for verification or publication.
ALTER TABLE mobster_creator_multipart_session
    ADD COLUMN completed_version_id TEXT
        CHECK (completed_version_id IS NULL OR
               (length(completed_version_id) BETWEEN 1 AND 1024 AND completed_version_id <> 'null'));
