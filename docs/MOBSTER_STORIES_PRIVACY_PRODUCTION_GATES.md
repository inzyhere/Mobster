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

## Authenticated original-media gateway candidate (migration 115)

The account-transition drain stops new direct provider grants before a public
account can become private. Its 900-second interval must exceed the longest
actual public provider/cache grant; the user sees a pending state and confirms
again after the interval. The authenticated original-media route checks active
session, current audience, block state, exact publication attachment and
immutable storage identity on every request and before returning each bounded
stream chunk. Private or transitioning media never gains a direct provider URL;
unsupported derivatives, external storage and comment media fail closed.
The app attaches credentials only to the exact known Mobster gateway and
bypasses private media caches. Previously downloaded or independently
redistributed copies cannot be revoked.

Do not enable the new gate until full CI, actual PostgreSQL app credentials,
real storage-origin reads, multi-account device tests, cache/redirect checks and
the aggregate free-tier byte/operation budget have all passed. Source tests do
not prove the current production service can deliver those media safely.

The original gateway is disabled unless explicit positive monthly private-provider-read bytes, private-egress bytes and private-origin operation allowances are configured. Each original GET reserves its entire requested range and two origin operations atomically before touching storage; failed/abandoned requests remain charged. Set `MOBSTER_PRIVATE_PROVIDER_READ_MONTHLY_BYTES`, `MOBSTER_PRIVATE_EGRESS_MONTHLY_BYTES`, and `MOBSTER_PRIVATE_ORIGIN_OPERATIONS_MONTHLY_BYTES` (the latter is an operation count using the existing ledger setting naming convention). These are conservative sub-budgets, not a substitute for a verified aggregate provider hard cap across other service traffic.

## Backblaze B2 version-aware alternative (not enabled)

Use `MOBSTER_STORY_STORAGE_PROVIDER=story_b2` with dedicated
`MOBSTER_STORY_B2_ENDPOINT`, `..._REGION`, `..._ACCESS_KEY_ID`,
`..._SECRET_ACCESS_KEY`, `..._BUCKET`. Endpoint must be the HTTPS B2 S3
regional endpoint. Do not share credentials or switch the configured bucket
while any uploads or cleanup jobs reference it. Restrict the key to a
dedicated private bucket and `mobster-stories-v1/` prefix, with only the
list/read/write/permanent-delete permissions needed. Object Lock/legal hold
and backup/replication of Story bytes must be disabled.

Migration 116 adds exact provider-version receipts and durable counters.
The gateway never exposes B2 URLs. It reads committed versions, verifies
returned version IDs, and validates bounded ranges. A write is counted
in a separately committed DB transaction before sending the API request.
SDK automatic retries are disabled; each part/final object permits at
most three write attempts, including uncertain failures and lost responses.
A conservative 7× storage reservation covers three full staged sets,
three final object versions, and one unnamed local verification inode.
No provider write is attempted when its attempt or usage reservation fails.

Separate UTC-day controls, all nonzero and below provider-enforced caps:

- `MOBSTER_STORY_B2_GET_DAILY`: read requests.
- `MOBSTER_STORY_B2_PUT_DAILY`: write requests.
- `MOBSTER_STORY_B2_READ_BYTES_DAILY`: upstream bytes, charged before every read.
- `MOBSTER_STORY_B2_CLEANUP_LIST_DAILY`: dedicated listing budget.
- `MOBSTER_STORY_B2_CLEANUP_DELETE_DAILY`: dedicated version-delete budget.

The storage cap, ingress/egress budgets, and `MOBSTER_STORY_PROVIDER_READ_MONTHLY_BYTES`
also apply. Provider timeout/failure never refunds a dispatched reservation.
For cleanup, list *versions and delete markers*, permanently delete with
each exact VersionId, then list again. A versionless delete is forbidden.
Do not release quota until an empty result is confirmed, followed by
another empty check at least 10 minutes later. Recent writes get 10 minutes
for uncertain remote responses to settle. This reduces late-write risk;
it is not proof that a provider could not commit after the settling
period. Alerts, periodic operator orphan inventory and provider lifecycle
fallback are mandatory. Any unexpectedly excessive version count is a
fail-closed condition requiring operator intervention. Keep cleanup running
when admission is closed; blocked cleanup must be alerted and storage
reservations must remain held.

Before setting `MOBSTER_STORY_B2_VERIFIED_ENABLED=true` verify the exact
dedicated account's provider-side spending/usage caps and payment status,
current pricing, private bucket access, scoped permissions, current-version
and older-version deletion including hide markers, list pagination,
and physical purge under lost responses/restarts. Configure fallback
provider lifecycle rules with enough time for six-hour staging plus
24-hour publication; monitor actual purge. Test on generated media only
with a temporary bucket, not actual user data.

B2 provides 10 GB free account storage, but its free egress is tied to
three times average monthly stored volume. Short-lived media can have
very low monthly average storage and therefore little free egress.
Provider spending caps exist, but apply by day and changes can take
up to ten minutes. Class D cannot be capped; do not enable event
notification integrations. Never represent the code's limits as a
guarantee of a zero bill. Obtain real provider proof before activation.

Official references: [Permanent version deletion](https://www.backblaze.com/apidocs/s3-delete-object),
[version listing](https://www.backblaze.com/apidocs/s3-list-object-versions),
[multi-delete](https://www.backblaze.com/apidocs/s3-delete-objects),
[scoped S3 keys](https://www.backblaze.com/docs/cloud-storage-s3-compatible-app-keys),
[lifecycle rules](https://www.backblaze.com/docs/cloud-storage-lifecycle-rules),
[caps](https://www.backblaze.com/docs/cloud-storage-data-caps-and-alerts),
[cap propagation](https://www.backblaze.com/docs/en/cloud-storage-create-and-manage-caps-and-alerts),
[transaction pricing](https://www.backblaze.com/cloud-storage/transaction-pricing).

## Storage.to original proposal: prepared, not deployable

Official [REST API](https://storage.to/docs/api) documents file reservation,
a single presigned PUT upload flow for this product's bounded Story media
size, confirmation against a reserved file ID, status, and DELETE. It does
**not** document a private raw-byte or Range download API, immutable read
pin, irreversible purge verification, replay/idempotency contract or a
recovery lookup for ambiguous reserve/init/PUT responses. Single-PUT abort
is not documented (multipart abort is). A public share landing page is not
a raw retrieval contract. Do not scrape it, guess an endpoint or follow an
untrusted redirect.

[Terms of service](https://storage.to/terms), updated December 9, 2026,
explicitly require a custom plan for media-backend, origin or CDN use.
The free file-sharing API does not confer that permission. [Paid-plan
documentation](https://storage.to/help/paid-plans) describes recovery of
recently expired files; DELETE/status 404 cannot prove permanent erasure.
No actual provider upload or request has been made for this adapter.

The isolated `story_storage_to_preview.py` implements synthetic contract
tests and independently useful cryptographic/lifecycle logic:

- Segmented AES-256-GCM with a random key per stored object, random nonce
  per frame, and authenticated resource ID, part, offset, total and frame
  length. An application-owned, non-restorable and erasable key vault is
  REQUIRED. Provider stores ciphertext and opaque filenames only. Neither
  the key nor provider share URL is sent to Android. A restorable Neon
  record containing plaintext DEKs would not meet the erasure requirement.
- Generated images and MP4s are decoded through bounded unnamed scratch
  inodes; Range retrieval checks AES-GCM authentication before each
  returned segment. Existing Stories API still supplies user-session,
  expiry, audience, DB-activation and block checks. The synthetic transport
  is not wired into it.
- Explicit receipt journal must durably commit before each remote mutation;
  reserved file ID and owner token are recorded before PUT. Unknown
  response states never automatically reissue a resource creation and
  retain quota/cleanup ownership. Single-PUT ambiguity still requires
  actual provider recovery/abort support. No app-visible URL or token.
- On deletion, destroy every app-held key BEFORE removing provider bytes.
  DELETE or 404 alone does not release quota. Only a positive irreversible
  purge proof permits clearing owner capability metadata. This proof is
  provided by fixture transport only; the real provider must confirm it.
- Upload/download/operation reservations are mandatory before calls. A
  durable external quota ledger, private key vault, bounded encrypted
  staging and an immutable receipt journal are not yet provisioned.
  Must verify provider quotas and affordable cleanup independently, never
  count only successful calls, and retain unresolved reservations.

**Required before production implementation**: written permission for
Mobster's Stories media backend at ₹0 with actual traffic limits; documented
authenticated private byte retrieval with Range and stable object identity;
documented idempotency or recover-by-operation lookup, including pending
single PUT accident/abort; documented true purge or immutable retention
bound, covering backup/paid recovery and CDN/cache; private allowlisted
upload/download destinations and an explicit scoped credential policy.
Confirm encryption/opaque file support and policy, and design independent
application key erasure and physically bounded cleanup. Then test actual
approved sandbox with generated media before turning on DB activation.

`MOBSTER_STORY_STORAGE_PROVIDER=story_storage_to` deliberately returns
`storage_to_contract_unverified` even if every environment flag and DB
activation permission is set. No production wire transport is supplied;
existing private filesystem, unversioned S3 and B2 options are unchanged.
A future provider reply must be reviewed before making any network call.
