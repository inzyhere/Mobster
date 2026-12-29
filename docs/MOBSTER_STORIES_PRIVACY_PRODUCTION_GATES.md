# Stories and private-account launch gates

## Story storage

A private file store remains useful for tests or an operator-owned persistent
volume, not Render's disposable filesystem. A dedicated S3-compatible option
is available without exposing provider URLs. Set
`MOBSTER_STORY_STORAGE_PROVIDER=story_s3` and the dedicated
`MOBSTER_STORY_S3_ENDPOINT`, `..._REGION`, `..._ACCESS_KEY_ID`,
`..._SECRET_ACCESS_KEY`, `..._BUCKET` variables. Never reuse the catalogue
bucket or grant general account administration permissions.

Before setting `MOBSTER_STORY_S3_VERIFIED_ENABLED=true`, operators must
demonstrate (using a disposable test bucket):
- No public access, no versions or snapshots retaining removed content, no
  provider restore/archive or backup of story bytes.
- Bounded aggregate physical storage reservation, ingress and egress,
  and separate `MOBSTER_STORY_PROVIDER_READ_MONTHLY_BYTES` cap, sized
  below the verified provider allowance; account for operation quotas and
  retry overhead independently. Free allowance is not a billing cap.
- PUT, bounded Range GET, list, multi-object delete and verified empty
  prefix work with the exact credential, endpoints, and bucket.
- Expired/deleted data immediately becomes inaccessible in app, even during
  provider downtime, with a functioning independent cleanup worker. Measure
  physical purge lag across restart/idle/outage and alert on outstanding jobs.
- Configure provider-enforced fallback expiration if supported, longer than
  24h published lifetime plus 6h upload window, never as a replacement for
  cleanup. Neon lifecycle is documented as not enforced.
- Never enable production solely because source mock tests pass.

Official docs: [Neon storage](https://neon.com/docs/storage/overview),
[Neon quotas](https://neon.com/docs/introduction/plans),
[Render free](https://render.com/docs/free),
[Cloudflare R2 subscription](https://developers.cloudflare.com/r2/get-started/),
[R2 pricing](https://developers.cloudflare.com/r2/pricing/).

## Privacy runtime database role

The production migration owner must not be the application connection role.
A PostgreSQL role owning the managed service or granted BYPASSRLS may ignore
even FORCE RLS. Create a dedicated LOGIN role with NOSUPERUSER/NOBYPASSRLS,
no role creation, no DB creation and no membership in the migration-owner
role. Grant USAGE only on the application schema and individually enumerate
required table/sequence/function privileges from tested application and
worker operations. Keep DDL/migration credentials separate. Avoid broadly
granting TRUNCATE, trigger creation, schema creation or ownership. Restrict
membership and check inherited privileges, not only role attributes.

With actual app credentials verify:
```sql
SELECT current_user, session_user, row_security_active('content_item');
SELECT rolsuper, rolbypassrls, rolcreaterole, rolcreatedb
FROM pg_roles WHERE rolname=current_user;
```
First query must show RLS active; all flags false. Verify every other
content-bearing table/route including accounts, search, cached feed,
comments, notifications, attachment URLs, direct links, delivery, HLS,
and viewer-scoped tokens after toggles, block, unfollow and removal.
Reject anonymous access and invalidate old cache objects; do not cache
private payloads across viewers.

Private activation is still unsafe while catalogue/provider URLs from prior
public reads remain valid (signed GETs and HLS grants). Implement or prove
revocable account-bound media requests at gateway and prevent public direct
provider URL issuance before flipping an account private. Verify existing
historical URL expiry or revocation, including all browser/CDN caches; no
source flag can retroactively invalidate third-party URLs. The dedicated
avatar exception exposes only the actual selected private verified JPEG,
not regular uploads. A selected regular source image is not exempt.
Do not enable `MOBSTER_PRIVATE_DELIVERY_VERIFIED_ENABLED` before these
runtime checks pass. Already downloaded bytes cannot be remotely revoked.
