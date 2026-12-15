-- Package ledger survives physical source deletion. Every remote write has
-- an exact durable inventory entry and a charged reservation before I/O.
CREATE TABLE mobster_hls_package (
    package_id uuid PRIMARY KEY,
    content_id uuid NOT NULL,
    owner_id uuid NOT NULL,
    source_sha256 char(64) NOT NULL CHECK (source_sha256 ~ '^[0-9a-f]{64}$'),
    source_version text NOT NULL,
    state text NOT NULL CHECK (state IN ('pending','processing','staging','ready','unsupported','failed')),
    attempts integer NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 3),
    lease_token uuid,
    lease_until timestamptz,
    next_attempt_at timestamptz NOT NULL DEFAULT now(),
    reserved_bytes bigint NOT NULL DEFAULT 0 CHECK (reserved_bytes BETWEEN 0 AND 201326592),
    inventory jsonb,
    stale_since timestamptz,
    UNIQUE(content_id,source_sha256,source_version),
    CHECK ((state IN ('processing','staging')) = (lease_token IS NOT NULL AND lease_until IS NOT NULL)),
    CHECK (state NOT IN ('staging','ready') OR (reserved_bytes>0 AND inventory IS NOT NULL)),
    CHECK (inventory IS NULL OR jsonb_typeof(inventory)='object')
);
CREATE TABLE mobster_hls_object (
    package_id uuid NOT NULL REFERENCES mobster_hls_package(package_id) ON DELETE CASCADE,
    relative_path text NOT NULL CHECK (relative_path ~ '^(master[.]m3u8|(144|240|360|480|720|1080)/(index[.]m3u8|seg[0-9]{3}[.]ts))$'),
    size_bytes bigint NOT NULL CHECK (size_bytes BETWEEN 1 AND 8388608),
    sha256 char(64) NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    object_version text,
    deleted_at timestamptz,
    PRIMARY KEY(package_id,relative_path)
);
CREATE INDEX mobster_hls_owner ON mobster_hls_package(owner_id) WHERE reserved_bytes>0;
CREATE INDEX mobster_hls_jobs ON mobster_hls_package(next_attempt_at) WHERE state IN ('pending','processing','staging');
CREATE INDEX mobster_hls_stale ON mobster_hls_package(stale_since);
