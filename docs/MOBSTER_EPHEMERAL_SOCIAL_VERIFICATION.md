# Ephemeral social rollout and verification

Stories, personal encrypted messages, private-account access, Live rooms and player fixes share Mobster's existing account, native navigation, WorkManager and PostgreSQL architecture. Migrations 108–113 are additive source changes. Do not apply them to production merely because the source is present.

## Candidate behavior
- Stories expire 24 hours after publication. Upload parts and abandoned batches are bounded, private, and cleaned using the same durable job and reconciliation paths. Story photos and videos are not added to the public catalogue or offline library. Story replies and explicit owner mentions use encrypted DM references; unavailable or expired references reveal no media copy.
- The default Story/Live audience is signed-in accounts, with a followers-only choice; private accounts accept approved followers only. Existing access checks and follow/block relationships remain authoritative.
- The DM relay handles encrypted envelopes and verified-device linking/history transfer. Do not enable it until two real Android devices complete enrollment, SAS verification, mutual/request/block rules and history transfer without plaintext on the relay.
- Live uses a single-broadcaster pilot with explicit verified capacity and a bounded concurrent unique-viewer lease. No VOD or disk-based HLS archive is created. Host cleanup acknowledgement and measured network capacity remain production prerequisites.
- Source/rights policy permits offline downloads of eligible public visual media for signed-in viewers only after independently accepted public-domain evidence or the creator's explicit permission to distribute those exact verified bytes. Private, blocked, withdrawn, ephemeral and third-party restricted content is excluded. Revocation stops new grants; existing provider URL validity must be accounted for before private-mode activation.
- Native short routing uses canonical short identity, verified portrait/square metadata and duration; previously misclassified legacy native assets re-route on decoded metadata. A separate bounded backfill can index those existing assets without resetting user history or adding duplicate players. Music remains separate.

## Release gates
1. Full backend tests with disposable Unix-socket PostgreSQL; new migrations twice, real generated media, cleanup, privacy, encrypted relay and authorization regressions. Never use production data for testing.
2. Android release Kotlin compilation, JVM/Robolectric tests and release lint in `.github/workflows/ephemeral-social-verification.yml`. That workflow is test-only and consumes no signing key or production credentials. It does not create an APK.
3. Only after both gates pass, one separate owner-authorized signed candidate, verified by certificate fingerprint, package, ABI, alignment, ZIP integrity and SHA-256. Perform physical-device gestures/navigation, Stories and E2EE tests before enabling unverified features.
4. Production remains feature-gated: a private storage host with durable deletion, a hard no-overage budget and verified access is required. Storage.to connectivity and private/revocable delivery have not been verified; no direct Storage.to integration is active. `MOBSTER_PRIVATE_DELIVERY_VERIFIED_ENABLED`, `MOBSTER_DM_REVIEWED_ENABLED` and `MOBSTER_NATIVE_EPHEMERAL_CAPACITY_VERIFIED` must stay disabled until their respective proof exists. Do not bypass provider access controls, expose private media URLs or retain live stream recordings.

## Verification and failure handling
The canonical branch trigger `[ephemeral-social-verify] [skip render]` runs the isolated verification workflow. A failed or missing test, compilation, or lint result blocks the signed APK. Keep feature flags disabled and do not roll out unverified migrations or provider credentials. Re-run on the corrective canonical source commit, not a stale recovery branch. An APK success is not proof of production storage or multi-device security.
