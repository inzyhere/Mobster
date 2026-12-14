# Mobster backend

This is the Mobster-owned API package. It brings the existing Neon-backed media
catalogue, discovery feed, creator uploads, social publishing, moderation, private
media delivery and recommendation engine into the Mobster repository.

## Runtime

- Host: Render web service, Python/Gunicorn.
- Database: existing Neon project (currently named `FluxHub`), production branch.
- Storage: existing private Neon bucket `fluxhub-private`; existing object keys are
  retained to avoid breaking stored media references.
- Identity: Firebase Authentication project `mobster-cac5b`. The API verifies
  Firebase ID-token signatures and project claims, then maps the verified Firebase
  UID to a stable Mobster account UUID in `mobster_firebase_identity`.
- Android sends Firebase ID tokens. The server never trusts a client-supplied UID
  or account UUID.

Historical SQL table names `fluxhub_*` are retained as an internal compatibility
layer for already-migrated production data. They are not public product names.
Do not rename or drop these tables during this migration.

## Environment

Required:
- `DATABASE_URL`: Neon PostgreSQL runtime connection.
- `FIREBASE_PROJECT_ID=mobster-cac5b`.
- `MOBSTER_CURSOR_SECRET_HEX`: at least 32 random bytes encoded as hex.
- `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_ENDPOINT_URL_S3`,
  `AWS_REGION`, and `MOBSTER_STORAGE_BUCKET=fluxhub-private`.

Optional:
- `MOBSTER_APPLY_MIGRATIONS=true` and `MOBSTER_MIGRATION_DATABASE_URL` for a
  controlled one-time migration run. Leave disabled during normal service starts.

## Routes

- `GET /health`: process liveness.
- `GET /ready`: database and private object-storage readiness.
- `POST /v1/me/account-profile`: resolves the Firebase-linked Mobster account
  immediately after sign-in.
- `GET /v1/topics`, `GET /v1/feed`, `POST /v1/feed/events`,
  `GET /v1/feed/feedback`: discovery feed and bounded feedback.
- `POST /v1/uploads`, `POST /v1/uploads/{uploadId}/finalize`,
  `GET /v1/me/uploads`: private upload sessions and finalization.
- `GET /v1/catalogue/assets/{contentId}`,
  `POST /v1/catalogue/assets/{contentId}/rights-declarations`,
  `POST /v1/catalogue/assets/{contentId}/publish`: creator asset lifecycle.
- `POST /v1/social/posts` and moderation/rights-review routes: social publishing
  and independent review.

## Deployment boundary

Creator publication is fail-closed. The source includes a separate ClamAV/FFprobe
outbox worker, but no production worker is assumed to be running. Until a trusted
worker processes scan and metadata jobs, newly uploaded media must remain private
and non-publishable. Never fake a clean scan or bypass rights, safety, moderation
or availability gates.

The API migration is complete only after `/ready` passes, the authenticated
account-profile route is verified, and Android uses the Mobster API URL for the
migrated route.

## Native posts and client playback

Apply migration `060_native_posts.sql` with the existing migration runner before
deploying this API. It retains the original first attachment for older clients,
adds ordered image IDs and a parent comment ID, and permits feedback on published
catalogue assets. Check `/ready` after deployment.

| Authenticated route | Contract |
| --- | --- |
| `POST /v1/social/posts` | Send an `Idempotency-Key`, `postType`, `body` and `visibility`. For a public gallery send 1–10 distinct, already published image UUIDs in `attachmentContentIds` in display order. A single image, MP3 or video can use `attachmentContentId`. |
| `GET /v1/feed` | Use `surface=home` or `surface=shorts`. Continue the same feed session with the returned opaque cursor. The response includes viewer reactions, author details and visible media IDs. |
| `GET /v1/community/posts/{id}` | Resolve a shared post or catalogue asset with the current viewer's access checks. Share the HTTPS landing path `/post/{id}`. |
| `POST /v1/community/media/{id}` and `POST /v1/community/assets/{id}` | Request a temporary media grant when a post or asset is displayed. Use the post route for the primary attachment and the asset route for additional images. Keep grants out of history, shares and persistent caches. |
| `POST /v1/community/likes` | Send `postId` and one of `reaction` (`like`, `dislike`, `none`), `notInterested` (boolean) or the legacy `liked` boolean. Player library writes to the liked and disliked collections can include `postId` and the stable media reference to update both records atomically. |
| `GET /v1/community/comments` | Send `postId`, optionally `parentId` for a thread and `cursor` for the next page. Reply counts respect moderation and account blocks. |
| `POST /v1/community/comments` | Send `action=create`, a client-generated `commentId`, `postId`, `body` and optionally an approved top-level `parentId` from that post. Reuse the comment UUID for retries. The author sees a pending comment until review. |

Both platform upload finalization and creator storage publication accept optional
`videoMetadata` with integer `width`, `height` and `durationMs`. Use display
dimensions after rotation. Portrait clips up to 180 seconds qualify for Shorts.
Clients without dimensions can still upload ordinary videos.

Android uses the existing discovery bridge to query public indexes concurrently.
It validates Instagram, Facebook and X video routes with the bundled yt-dlp
extractors before ranking them. X uses public syndication. A video must be
accessible without credentials and pass the public media checks. A provider
can disable extraction or embedding. A missing result is never proof of playback.
Direct search and playback can offer the platform's HTTPS embed on user action.
The app keeps platform attribution and requests playable streams on demand.
