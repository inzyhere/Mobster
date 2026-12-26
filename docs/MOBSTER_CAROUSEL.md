# Carousel research, audit and implementation plan

## Evidence before implementation

The official [Instagram Help article](https://help.instagram.com/269314186824048),
[Instagram announcement](https://about.instagram.com/blog/announcements/share-multiple-photos-and-videos-in-one-post),
[Meta announcement](https://about.fb.com/news/2017/02/share-multiple-photos-and-videos-in-one-post/)
and [Android listing and screenshots](https://play.google.com/store/apps/details?id=com.instagram.android)
were attempted. This environment denied all four destinations at CONNECT (403).
No Instagram device was available. These are research leads, not verified current
Android evidence. No screenshot measurements or app observations are claimed.
A later independent review accessed Meta's [Japanese-language 2017 carousel announcement](https://about.fb.com/ja/news/2017/02/instagram_sharemultiple/).
It confirms the original single-post design: mixed photos/videos, horizontal
paging, first-item cover, reordering/removal, one caption and shared engagement,
and page indicators. It also describes per-item editing. This verifies the
historical interaction model, not contemporary Android screenshots, dimensions,
current limits or exact gestures. Crop/trim and visual device validation remain
open rather than being claimed as implemented.

The following are Mobster decisions from the request and source audit.

| Area | Mobster target | Instagram evidence missing |
|---|---|---|
| Create, albums, selection | Current Create sheet, system album/document access, numbered adaptive grid, ten visual items or one audio | Current routes, columns, spacing, badge states, limit |
| Editing | Fit originals, swipe preview, move and remove, first item is cover | Crop, trim, ratio choices, drag behavior |
| Navigation and details | Back to selection, one caption, existing mention rules, plain hashtag text, public rights confirmation | Draft lifetime, settings, cover and tag UI |
| Transfer | Account journal and WorkManager, progress, retry, cancel and confirmed completion | Progress location, cancellation and retry semantics |
| Viewing | One parent, horizontal pager, counter and dots, user-initiated native playback, shared comments, replies, likes, shares, saves | Player gestures, animation, detail and edit behavior |
| Presentation | Clear Glass V3 state map 31–36, 40, 43, 50–51, theme typography, outlined icons, 48 dp controls, loading/error and empty states | Current Android typography, stroke weights, touch bounds, accessibility and transitions |

## Audited cause

MobsterCreateScreen sends PHOTO to MobsterNativeUploadsScreen. Its per-file
nativeItem queue creates independently published catalogue assets, which Home
also renders as posts. The POST path already submits one social request, but
MobsterBackgroundPost publishes each direct file publicly before that request.
A slow, cancelled or failed submission can expose individual files. Separate
existing/local arrays reorder interleaved choices. MobsterPostMediaPolicy,
PostgresFeedRepository, migration 060, annotate_posts and PostGallery all assume
image-only extras. Migration 087 only excludes the primary attachment from
standalone video notices. My uploads and dedicated media imports must stay independent.

## Dependency order and acceptance

1. Migration 102 extends the existing primary ID and ordered UUID array, keeps
   the legacy field name and ten-item ceiling, and marks post-only transfers.
   Preserve all rows and previous migrations. Apply before deploying the API.
2. upload_service and http_api stage verified files under the owner and post job.
   feed_repository locks and validates all files, promotes and writes one
   idempotent parent in the transaction. No missing, foreign or duplicate item
   may result in a visible subset. Preserve legacy single and library requests.
3. Gate feed, creator, grant, engagement, notifications and withdrawal on the
   complete set. Return ordered IDs and media types. Keep reusable uploads
   independent of parent removal. Expire abandoned stages via storage maintenance.
4. Reuse Create and the community composer. Persist an ordered selection and
   stable keys across rotation and queue retries. Check content, permission,
   digest, size and session. Keep standalone upload modes and old queue decoding.
5. NativePostCard, profile and shared details use the same parent. Test both
   first-item types, swipes, preview reorder/remove, saves, editing and withdrawal.
6. Run isolated PostgreSQL upgrade and transfer tests, backend discovery,
   Kotlin compilation, JVM/Compose tests and lint without assembling an APK.
   Record actual scope. Gate rollout on review, migration, backend compatibility,
   real storage/device and accessibility checks. Older clients cannot play mixed
   galleries. Disable new submissions before server rollback and retain migration
   102 while mixed rows exist. Never down-convert or delete rows to roll back.

## Implemented contract

* Create → Photo opens the system visual picker in the existing Post composer.
  The OS controls available albums, grid and initial selection order. Review
  the numbered, adaptive grid in Mobster before Publish. Move earlier/later,
  remove, add from Files or My uploads, and use Next or Edit media without
  resetting the draft. The first item is the cover. Originals fit inside the
  preview. There is no new crop, trim, alternate cover or hashtag tool.
* One account-scoped WorkManager job persists an ordered list of URI metadata
  and existing content IDs. Old jobs read existing items first as before.
  A user may leave once the journal accepts the job. Cancel before commit
  prevents publication. A request already committed can still succeed and
  needs withdrawal in My posts. Check My uploads for retries and errors.
* Use the existing authenticated `POST /uploads` and transfer with a stable
  key per device item. The 1 GiB limit, quotas, content-type detection, size,
  SHA-256, object version and moderation checks apply. Container detection
  cannot guarantee full decodability. Send `POST /uploads/{uploadId}/finalize`
  with `sha256`, `publishImmediately: true`, `attested: true`, and the optional
  `postJob` UUID. With that UUID, approval is for the parent transaction only.
  A verified new file returns HTTP 202 and a private draft content ID.
  Omitting the field preserves standalone publication behavior.
* Submit one `POST /social/posts` with that job UUID as `Idempotency-Key`,
  `visibility: "public"`, `body`, the cover's `postType` and either
  `attachmentContentId` or ordered `attachmentContentIds`. The server checks
  the full locked set against the authenticated owner and job before promoting
  drafts and inserting the parent in one transaction. A replay returns the same
  post ID. Changing order or content under that key conflicts. The worker
  validates the confirmation against the submitted order.
* Feed, profile and detail responses pair `attachmentContentIds` with
  `attachmentMediaTypes`. Request a short-lived grant at
  `POST /community/media/{postId}` for the cover or append `/1` through `/9`
  for subsequent pages. Only the settled page can take foreground playback.
  Engagement, saved references and notices address the parent. Owners can send
  `postId` and `body` to `POST /me/posts/edit`. Withdrawal removes the parent
  and its exclusive files from visibility. Independent uploads survive.

## Rollout and verification

1. Obtain production approval. Review backup, migration lock time and storage
   retention before applying migration 102 with the existing migration runner.
   It adjusts the gallery constraint and notification functions, adds nullable
   `content_item.post_job` and a partial index, and retains all previous data.
   No historical posts or uploads are merged or backfilled.
2. Verify migration status, deploy API and worker before the Android client.
   Check a disposable account for one ordered post, indexed grants, visibility
   and one follower notice. Keep the existing staging cleanup switch
   `MOBSTER_ENABLE_STAGING_CLEANUP` off until provider permissions and retention
   are approved. When enabled, post drafts older than seven days are expired.
   Cleanup checks references, session expiry, retention and object identity,
   then confirms provider deletion before releasing quota.
3. Local checks used disposable PostgreSQL 16, generated PNG and silent MP4
   fixtures, a test bearer resolver and simulated storage. The regression in
   `backend/tests/test_native_posts_postgres.py` drives the HTTP API, replays
   submission and checks feed, profile, details, grants, reactions, replies,
   saves, notices, withdrawal and cleanup. A separate local loopback run used
   Kotlin submission and response parsing with injected HTTP transfers. A
   disconnect followed by a lost confirmation produced two verified uploads,
   one ordered photo/video post and no visible intermediate post.
4. Android debug compilation, JVM/Robolectric tests and lint used JDK 21,
   SDK 37 and a local Gradle init script with the template client ID. Google
   services processing and Python packaging were excluded. No APK was built.
   Before release, test actual gallery ordering and grants, rotation, TalkBack,
   playback and audio focus, large-file transfers, loss of connectivity and
   process recovery on Android, then confirm live storage and worker behavior.

## Free deployment: bounded staging maintenance

The existing free WSGI API can now perform the exact lifecycle cleanup on real
successful authenticated upload/account demand; enable
`MOBSTER_ENABLE_STAGING_CLEANUP=true` on the API. The same bounded maintenance
function is reused by the dedicated worker. Expired unpublished post drafts
(7 days) and unfinalized upload staging (24-hour post-expiry grace) use the
existing row locks and provider deletion confirmation. Only up to two items
per lane are attempted per API process wake, at most hourly after success,
or after a five-minute backoff on later genuine demand after failure. No
healthcheck trigger, always-on service, or external keepalive is required.
A sleeping API does not process jobs until relevant traffic returns.
Published content is not swept and quota remains reserved if deletion cannot
be confirmed. Operational logs contain only counts and phase names.
The independent antivirus and metadata jobs still require the trusted scanner
and extractor; the relay does not consume their retry budgets, skip security
checks or mark them complete. Render Free is 512 MB RAM and provides no free
background-worker compute plan; ClamAV recommends at least 3 GiB with current
signatures. See https://render.com/docs/compute-plans and
https://docs.clamav.net/manual/Installing/Docker.html.

## Optional, expiring operator scan bridge (legacy gated uploads)

Immediate public carousel finalization remains unchanged. The legacy scan and
metadata outbox can be drained by a trusted operator runtime with fresh ClamAV
and FFprobe without exporting branch-wide storage or database keys. The API
retains storage promotion and database state transitions. `RemoteUploadWorker`
is disabled by default and exposes only two internal POST routes when
`MOBSTER_REMOTE_UPLOAD_WORKER_TOKEN` (random 32-byte hex) and
`MOBSTER_REMOTE_UPLOAD_WORKER_EXPIRES_AT` (explicit UTC expiry) are present.
The operator client runs `python backend/remote_worker_client.py --max-jobs 24`
after local `--check`; configure its API origin and short-lived token through
environment secrets, not Git or user-visible logs.

The server claims a single eligible outbox row using the existing database
lease/owner/attempt mechanism, copies the exact finalized object to its
deterministic immutable key, and issues a single short-lived GET for that
object. The trusted worker downloads, independently verifies the exact size
and SHA-256, performs a real scan or metadata extraction, and returns evidence
with the lease-bound signed ticket. Completion uses the existing worker's
publication-independent safety transitions and exact object-version checks;
it does not recopy inspected bytes or claim other jobs. Repeated or expired
claims cannot complete twice. Failed or unreturned jobs retain existing
backoff/lease behavior and unpublished content remains unpublished. The
operator bridge bounds transfers at 64 MiB per item; larger legacy jobs use
the dedicated worker. Standard user traffic cannot wake or access the bridge.
This is an on-demand drain mechanism, not a claim of an always-running free
antivirus service. Disable/expire the operator token once a drain completes.
