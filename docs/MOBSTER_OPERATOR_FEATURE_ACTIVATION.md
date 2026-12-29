# Operator-controlled feature activation (migration 119)

Migration 119 creates four additive, default-off switches. The service never
writes these rows; a separately authenticated restricted runtime login reads
them at request time. The operator database login owns the table. Database
activation is not proof of security, storage delivery, actual device E2EE,
or streaming availability. Keep all existing environment/operational proof
gates enabled only when independently verified.

| Switch | Boundary | Verification that remains mandatory |
| --- | --- | --- |
| stories | New story requests, delivery and publication | Temporary gateway, upload/view flags, storage provider/version verification, budgets, cleanup |
| dm | DM admission and capabilities, including pilot admission | Reviewed-release or explicit pilot conditions, SDK/device tests, recipient/verification policy; device-linking and history-transfer gates |
| private_enrollment | Creating a new private account or transitioning an existing account into private mode | Restricted runtime role, RLS and private original-media gateway; previously signed URL drain and verified delivery |
| live | Starting/joining ephemeral native Live sessions | Media ingest/delivery proof, gateway, room authorization, budgets, cleanup, no recording |

The activation switch must **not** be used to relax privacy/RLS, accepted
private-account follow approvals, denial/revocation of private media URLs, or
existing private-account follow and block enforcement. Returning a private
account to public mode, access revocation, expiry/reconciliation, closing a
live session, and cleanup must remain available irrespective of the switch.
Normal public signup and public content discovery are not disabled when
private enrollment is disabled.

## Operator-only bootstrap

Run migration 119 with the trusted migration/owner login, never the service
runtime credentials. The migration removes grants inherited from default
table ACLs. After any blanket table grants, explicitly restrict this table:

```sql
-- Replace mobster_runtime with the actual verified runtime role.
REVOKE ALL ON TABLE mobster_feature_activation FROM PUBLIC, mobster_runtime;
GRANT SELECT ON TABLE mobster_feature_activation TO mobster_runtime;
```

The actual runtime login must be independent of the owner (including
inherited memberships), without SUPERUSER, CREATEROLE, BYPASSRLS or write
privileges to the activation table, including column-level write privileges.
Do not use an administrator connection followed by SET ROLE. The service's
activation reader denies a privileged session login even if the effective
role looks restricted. Reconnect with the independent runtime credential and
confirm only SELECT is permitted. Never log or commit credentials.

Read-only status:

```sql
SELECT feature, enabled, changed_at, change_ref
FROM mobster_feature_activation ORDER BY feature;
```

Before changing a switch, record independently verified deployment/build
SHAs, storage/device/privacy/streaming checks, and applicable approvals.
Archive the proof outside this table. The reference below is an audit pointer,
not an automatically asserted verification or a replacement for existing
operational gates. Activate one independently approved feature at a time
(and substitute the actual evidence reference):

```sql
BEGIN;
UPDATE mobster_feature_activation
SET enabled=true, changed_at=clock_timestamp(), change_ref='verified-release-ticket'
WHERE feature='stories' AND enabled=false
RETURNING feature,enabled,changed_at,change_ref;
COMMIT;
```

Observe actual service admission and authenticated client capabilities; verify
inactive features remain unavailable and existing privacy controls still
enforce authorization. An environment proof gate that remains false must
continue to block activation, even with a DB switch set true.

Emergency rollback (operator only; no schema or user-data deletion):

```sql
UPDATE mobster_feature_activation
SET enabled=false, changed_at=clock_timestamp(), change_ref='rollback-ticket'
WHERE feature='stories';
```

Missing table, missing rows, unavailable database, prohibited runtime
credentials, or malformed activation config fail closed. Disabling admissions
does not suspend safety-critical cleanup, authorization, privacy or revocation.

## Production preparation (before any enable)

1. Confirm the production DB migration ledger against the reviewed commit. Use
   a verified recovery checkpoint; run the ordered migration runner with a
   separate migration/owner credential. Do not change deployed schema while
   the old service cannot tolerate it. All four rows remain false.
2. Provision a dedicated independent PostgreSQL LOGIN role for Mobster runtime
   (not the migration owner or a member of an elevated Neon role). No
   SUPERUSER, CREATEROLE, CREATEDB, REPLICATION or BYPASSRLS. Configure its
   password through the database provider's protected credential workflow;
   do not paste credentials in chat, Git, logs, or SQL receipts.
3. For a database schema dedicated to Mobster, the migration owner grants the
   runtime schema usage, the CRUD required by the existing application, and
   sequence usage. Keep the two operator-controlled tables read-only and
   never grant CREATE in the application schema. For example, after verifying
   the actual role and schema names (use the appropriate schema, not database-
   wide grants):

   ```sql
   -- EXAMPLE ONLY: replace schema and role with verified names.
   GRANT USAGE ON SCHEMA mobster_schema TO mobster_runtime;
   GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA mobster_schema TO mobster_runtime;
   GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA mobster_schema TO mobster_runtime;
   REVOKE ALL ON TABLE mobster_schema.mobster_feature_activation,
     mobster_schema.fluxhub_schema_migration FROM mobster_runtime;
   GRANT SELECT ON TABLE mobster_schema.mobster_feature_activation,
     mobster_schema.fluxhub_schema_migration TO mobster_runtime;
   ```

   Verify inherited/schema privileges as well: REVOKE of a direct grant alone
   does not remove privileges inherited from PUBLIC or another role. Do not
   revoke permissions from unrelated roles or modify the old production user
   blindly. Repeat this review after later migrations; never grant broad
   default write ACLs for the two operator relations.
4. Set the service `DATABASE_URL` to the separate runtime credential through
   Render secret configuration. When migrations are needed, use a dedicated
   migration process or separate `MOBSTER_MIGRATION_DATABASE_URL`; leave
   `MOBSTER_APPLY_MIGRATIONS=false` for ordinary web/worker processes. Do not
   expose the migration credential to the Android app or ordinary service
   process. Keep verified operational protection switches configured separately.
5. Using the **actual runtime credential**, run the read-only preflight
   `python -m backend.mobster.runtime_preflight` (from repository root) or
   `python -m mobster.runtime_preflight` (from `backend/`). It returns only
   boolean checks. It verifies independent login, no elevated inherited role,
   no schema creation, active/forced content RLS, no content ownership, and
   read-only operator/ledger relations. The public `/ready` response includes
   the boolean `dependencies.restrictedRuntime` without exposing credentials.
   A green schema check alone is not proof of a safe runtime role. A false
   restricted-runtime check blocks new private enrollment even if its database
   switch was set true.
6. While all four switches are off, verify service health and existing public
   routes; confirm actual signup/profile/follow behavior on signed Android,
   provider approval + real deletion/budget proofs, DM device test, and bounded
   live host readiness. The zero-cost provider approval is an external
   dependency. A DB switch cannot supply credentials, contractual permission,
   cloud capacity, or physical-device proof.
7. Only after an individual feature's independent gates are met, the operator
   can enable its DB row without an Android rebuild. On disable, existing
   account protection and cleanup must still work. Keep source and deploy SHAs
   in the change reference and record a rollback plan. Never enable all four
   merely because CI passed.

## Cleanup on the existing free API service (migration 120)

The regular worker remains supported. Free deployments without an always-on
worker can configure `MOBSTER_EPHEMERAL_CLEANUP_ENABLED=true` and
`MOBSTER_EPHEMERAL_MAINTENANCE_RELAY_ENABLED=true` on the API after migration
120, while the four feature switches remain off. A *completed successful* native
capability request or authenticated Live control slot request can then wake a
bounded cleanup: durable DB lease, stale-room reaper, two objects per provider
lane, and a retry receipt. No public health-check wake or media upload.

For long idle periods, a trusted scheduler can call `POST
/internal/ephemeral-cleanup` with no body using a separately generated 32-byte
hex `MOBSTER_EPHEMERAL_MAINTENANCE_TOKEN_HEX` as its bearer credential. Save
that secret only in the service and scheduler's protected configuration.
The trigger is default-off without the secret and both relay flags. A 202 is
only acceptance of a wake, not cleanup or provider deletion proof. Inspect
`mobster_ephemeral_maintenance.last_completed_at,last_success` and the actual
cleanup queue; provider errors may still need retry. Never equate a completed
pass with erasure. Do not deploy a paid worker or keep the free service awake
without first verifying shared hosting/transfer capacity. Request expiry and
revocation continue even if a scheduler or worker is unavailable.
