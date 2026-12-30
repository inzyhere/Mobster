# Moderation transaction trigger prerequisites

The isolated restricted-role verification found that an existing content
state transition trigger reads `mobster_realtime_producer_config` even when
follower invalidation is disabled. The operator runtime must have read-only
permission for that existing configuration and the existing realtime
invalidation queue's SELECT/INSERT/UPDATE privileges if the feature is
enabled, in addition to the scoped moderation tables and pre-existing
journal/publication trigger permissions. Do not grant owner, superuser,
BYPASSRLS, schema creation or blanket table access. The test fixture now
mirrors these prerequisites. Production roles have not been changed.
