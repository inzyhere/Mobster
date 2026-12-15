-- The worker and delivery share the same verified source identity.
-- No credentials are exposed by this internal view.
CREATE VIEW mobster_caption_source AS
SELECT c.content_id,c.creator_account_id AS owner_id,
       'neon_object_storage'::text AS provider,u.storage_object_key AS source_ref,
       u.verified_sha256 AS source_sha256,u.object_version AS source_version,
       u.actual_size_bytes AS size_bytes,c.published_at,
       NULL::text AS subject_hash,NULL::text AS namespace,NULL::text AS provider_version
FROM content_item c JOIN fluxhub_upload_session u ON u.content_id=c.content_id
JOIN fluxhub_account a ON a.account_id=c.creator_account_id
WHERE c.source_type='catalogue_asset' AND c.media_type='video'
  AND c.mime_type IN ('video/mp4','video/webm')
  AND c.visibility='public' AND c.publication_state='published'
  AND c.rights_state='cleared' AND c.moderation_state='approved'
  AND c.safety_state IN ('clean','unscanned') AND c.availability_state='available'
  AND c.deleted_at IS NULL AND a.account_status='active'
  AND u.creator_account_id=c.creator_account_id AND u.state='verified'
  AND u.storage_provider='neon_object_storage'
  AND u.storage_object_key='private/fluxhub/immutable/' || c.content_id::text || '/' || u.verified_sha256
  AND u.object_version IS NOT NULL
UNION ALL
SELECT c.content_id,c.creator_account_id,'terabox'::text,s.upload_id::text,
       p.media_sha256,'terabox:' || s.upload_id::text || ':' || p.version_id,
       s.size_bytes,c.published_at,encode(sha256(convert_to(s.provider_subject,'UTF8')),'hex'),
       s.provider_bucket_id,p.version_id
FROM mobster_creator_upload_publication p
JOIN mobster_creator_multipart_session s ON s.upload_id=p.upload_id
JOIN content_item c ON c.content_id=p.content_id AND c.creator_account_id=s.owner_account_id
JOIN mobster_creator_cloud_connection k ON k.connection_id=s.connection_id
  AND k.owner_account_id=s.owner_account_id AND k.provider=s.provider
  AND k.provider_subject=s.provider_subject
JOIN fluxhub_content_storage_location l ON l.storage_location_id=p.storage_location_id
  AND l.content_id=c.content_id AND l.content_sha256=p.media_sha256
  AND l.size_bytes=s.size_bytes AND l.mime_type=c.mime_type
  AND l.provider_key=s.provider AND l.owner_account_id=s.owner_account_id
  AND l.provider_object_ref='creator-upload:' || s.upload_id::text
JOIN fluxhub_account a ON a.account_id=c.creator_account_id
WHERE s.provider='terabox' AND k.state='authorized'
  AND p.state='published' AND s.state='completed' AND p.version_id=s.completed_version_id
  AND p.version_id ~ '^[0-9]+$'
  AND c.source_type='catalogue_asset' AND c.media_type='video'
  AND c.mime_type IN ('video/mp4','video/webm')
  AND c.visibility='public' AND c.publication_state='published'
  AND c.rights_state='cleared' AND c.moderation_state='approved'
  AND c.safety_state IN ('clean','unscanned') AND c.availability_state='available'
  AND c.deleted_at IS NULL AND a.account_status='active'
  AND l.state='healthy' AND l.verified_at IS NOT NULL AND l.deletion_status='not_requested'
  AND (l.retention_until IS NULL OR l.retention_until>now());

-- Charge caption retrieval attempts before network I/O, even after a crash.
CREATE TABLE mobster_caption_daily_traffic (
    utc_day date PRIMARY KEY,
    bytes_reserved bigint NOT NULL CHECK (bytes_reserved>=0)
);
