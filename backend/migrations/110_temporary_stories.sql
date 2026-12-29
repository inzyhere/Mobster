-- A Story never creates a catalogue asset. Its opaque object key is the segment UUID.
CREATE TABLE mobster_story_batch (
 batch_id uuid PRIMARY KEY, owner_id uuid NOT NULL REFERENCES fluxhub_account,
 client_operation_id uuid NOT NULL, request_digest bytea NOT NULL,
 audience text NOT NULL CHECK(audience IN ('signed_in','followers')),
 state text NOT NULL DEFAULT 'uploading' CHECK(state IN ('uploading','published','deleted','expired','cancelled')),
 expected_segments smallint NOT NULL CHECK(expected_segments BETWEEN 1 AND 10),
 revision bigint NOT NULL DEFAULT 0, created_at timestamptz NOT NULL DEFAULT now(),
 published_at timestamptz, expires_at timestamptz, deleted_at timestamptz,
 UNIQUE(owner_id,client_operation_id),
 CHECK(state<>'published' OR (published_at IS NOT NULL AND expires_at IS NOT NULL AND expires_at=published_at+interval '24 hours'))
);
CREATE INDEX mobster_story_creator ON mobster_story_batch(owner_id,published_at DESC,batch_id);
CREATE INDEX mobster_story_expiry ON mobster_story_batch(expires_at) WHERE state='published';
CREATE TABLE mobster_story_segment (
 segment_id uuid PRIMARY KEY, batch_id uuid NOT NULL REFERENCES mobster_story_batch ON DELETE CASCADE,
 position smallint NOT NULL CHECK(position BETWEEN 0 AND 9), UNIQUE(batch_id,position),
 caption text NOT NULL CHECK(length(caption)<=500), alt_text text NOT NULL CHECK(length(alt_text)<=500),
 mime text NOT NULL CHECK(mime IN ('image/jpeg','image/webp','video/mp4')),
 duration_ms integer CHECK(duration_ms BETWEEN 1 AND 60000),deleted_at timestamptz
);
CREATE TABLE mobster_story_upload (
 upload_id uuid PRIMARY KEY,segment_id uuid UNIQUE NOT NULL REFERENCES mobster_story_segment ON DELETE CASCADE,
 size_bytes bigint NOT NULL CHECK(size_bytes BETWEEN 1 AND 10000000000),
 digest bytea NOT NULL CHECK(octet_length(digest)=32),provider text NOT NULL,
 provider_expiry timestamptz, verified_at timestamptz,purged_at timestamptz,
 upload_expires_at timestamptz NOT NULL DEFAULT now()+interval '6 hours'
);
CREATE INDEX mobster_upload_expiry ON mobster_story_upload(upload_expires_at) WHERE verified_at IS NULL;
CREATE TABLE mobster_story_upload_part (
 upload_id uuid REFERENCES mobster_story_upload ON DELETE CASCADE, part_number integer CHECK(part_number>0),
 size_bytes bigint NOT NULL CHECK(size_bytes>0),checksum bytea NOT NULL,
 PRIMARY KEY(upload_id,part_number)
);
CREATE TABLE mobster_story_view (
 segment_id uuid REFERENCES mobster_story_segment ON DELETE CASCADE,
 viewer_id uuid REFERENCES fluxhub_account ON DELETE CASCADE,first_view_at timestamptz DEFAULT now() NOT NULL,
 PRIMARY KEY(segment_id,viewer_id)
);
CREATE INDEX mobster_story_viewers ON mobster_story_view(segment_id,first_view_at DESC,viewer_id);
CREATE TABLE mobster_story_report (
 segment_id uuid REFERENCES mobster_story_segment ON DELETE CASCADE,
 reporter uuid REFERENCES fluxhub_account ON DELETE CASCADE,reason text NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(),PRIMARY KEY(segment_id,reporter)
);
CREATE TABLE mobster_ephemeral_cleanup (
 upload_id uuid PRIMARY KEY REFERENCES mobster_story_upload ON DELETE CASCADE,
 attempts integer NOT NULL DEFAULT 0,next_attempt_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX mobster_cleanup_due ON mobster_ephemeral_cleanup(next_attempt_at);
