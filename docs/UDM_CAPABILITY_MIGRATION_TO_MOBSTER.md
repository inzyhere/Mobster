# UDM capability migration into Mobster

**Decision:** Mobster is the only active product. UniversalDownloadManager is not a second product or backend target. Reuse capabilities, not UDM's separate identity or infrastructure stack.

## Non-negotiable architecture

- Repository: `inzyhere/UniversalVideoExtractor`.
- Active Mobster branch: `feature/mobster-discovery-feed`.
- Identity: existing Mobster Firebase Authentication UID. Never create a parallel UDM account, password store, or passkey identity.
- Backend: existing Mobster versioned Firebase Functions API, Firestore, and Firebase Storage adapters.
- Authorization: existing Mobster account-deletion gate, public/private profile policy, staff memberships and permission checks.
- Media playback/extraction remains independent of backend availability. Never move third-party provider cookies, DRM secrets, signed URLs or playback credentials into Firestore.
- Keep the existing Mobster social post contract (text, in-app voice and uploaded audio). Creator video uploads are a separate media domain.
- No Firebase billing-plan changes, paid workers, paid scanning services or new paid infrastructure without explicit owner approval.

## Capability mapping

| UDM capability | Mobster destination | Migration decision |
|---|---|---|
| Separate username/password/passkey identity | Firebase Auth + existing Mobster identity API | Do not port a second identity system. Add supported Firebase sign-in methods to the existing account. |
| Creator profile and published uploads | `publicProfiles`, existing profile APIs, `creatorMedia` | Reuse Mobster username, visibility, discoverability, follow and block rules. |
| Resumable creator video upload | Firebase Storage + `creatorMedia` API | Port owner-scoped upload orchestration and server-side metadata verification. |
| Rights declaration | Creator-media domain | Require explicit creator declaration; never treat it as independently verified rights clearance. |
| Malware/safety scan | Processing job adapter | Fail closed until a real scanner is configured and hash-bound scan evidence is verified. |
| Video metadata extraction/transcoding | Processing job adapter | Do not mark processing ready without a real, verified processor. |
| Automatic publication | Creator-media domain | Publish only after verified upload, processing ready, rights cleared, safety clean and moderation approved. |
| Creator media in profile/feed | Creator profile + mixed feed API | Add only published, discoverable, policy-eligible media; respect private profiles, blocks and moderation. |
| Global discovery/index/ranking | Existing Mobster global discovery + unified index | Extend source registry, normalization, deduplication, cursor pagination and ranking; do not copy UDM Postgres repository as a second database. |
| Download queue, retries, scheduling, notifications | Mobster Android media engine | Keep download bytes and queue state local by default; sync only explicit user-owned metadata/settings when needed. |
| Built-in browser, history, tabs, bookmarks, cookies | Mobster Android browser module | Port client capabilities into Mobster; browser session secrets remain device-local. |
| Media source resolution/playback | Existing Mobster playback/extractor engine | Keep provider adapters and player independent from Firebase/API latency. |
| Owner upload status | Creator-media API and profile | Use one Mobster account and one upload status contract. |
| Admin/employee moderation | Existing Mobster staff permission system | Extend scoped permissions; never trust client role fields. |

## Implemented in this migration branch

- Public creator-video discovery is connected to the existing Home mixed feed; signed URLs are not written to persistent feed caches.
- Public profile creator-video listing is connected end-to-end: authenticated API, private/public visibility checks, accepted-follow checks, mutual-block checks, pagination, short-lived playback URLs and the existing Android Mobster player.
- Firestore composite index added for owner + publication state + creation time.
- Profile video list state is cleared when the viewer switches accounts or profile targets.

- `functions/creator-media.js`: validated video metadata, explicit rights declaration, owner-scoped upload record, upload metadata verification, creator upload listing and fail-closed publication gate predicate.
- `functions/api.js`: authenticated `POST/GET /v1/me/creator-media` and upload-completion endpoint.
- `functions/index.js`: API wiring.
- `storage.rules`: owner-only video upload path, server-record binding, 2 GB limit, video MIME restriction and no direct reads.
- `firestore.rules`: creator-media documents are server-only.
- `firestore.indexes.json`: owner/time listing index.
- Android `MobsterApi`: initial creator-video upload and status client.
- API tests and OpenAPI documentation.

## Remaining work — required before production

1. Finish validating the creator-video picker and upload/status UI on-device, including large-file and interrupted-upload behavior.
2. Add a durable processing-job state machine and idempotent job claiming/retries.
3. Integrate a real malware scanner and trusted hash-bound evidence. Scanner failure, timeout, mismatch or missing evidence must never become clean.
4. Integrate a real media metadata extractor/transcoder and verify output objects before setting processing ready.
5. Implement staff moderation actions with explicit `media:moderate` permission and an audit trail.
6. Implement automatic publication only when all independent gates pass; emit an idempotent publication event.
7. Run emulator and on-device tests for the profile and mixed-feed integrations, including privacy, block, report, safety and unavailable-object cases.
8. Extend global discovery with permitted providers and bounded ingestion; preserve provenance, canonical IDs, source-specific playback policy and cursor pagination.
9. Port browser and download-manager client capabilities into Mobster without duplicating backend identity or leaking local browser secrets.
10. Run unit, Firestore/Storage emulator, API contract and on-device tests; deploy only after explicit billing approval and real scanner/processor configuration.

## Honest runtime status

A Git commit does not deploy Firebase Functions, Firestore rules, Storage rules or indexes. The code in this branch is not proof of a live production service. A creator upload can be recorded and verified, but it cannot be advertised as automatically scanned, transcoded, moderated or published until the missing trusted processing services are deployed and tested.
