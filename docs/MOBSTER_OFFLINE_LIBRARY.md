# Smart Offline Library — issue #185

## Source contract

Separate-file playlist downloads capture the source playlist identity and observed occurrence order before scheduling. Positions are not derived from completion timestamps, and repeated video URLs at different source positions remain distinct. Missing or unavailable slots remain visible. WorkManager persists each selected occurrence and its selected format; published content URIs are recorded in the device-local playlist index independently of transient task history. Existing single-MP4 playlist downloads retain their independent complete-order validation.

Downloads displays logical playlist groups separately from standalone files, with numbered entries, explicit play/resume, next-item and offline autoplay using the existing native player. Watch progress is keyed by playlist identity and source position rather than a shared media URL. This is local and requires no backend or cloud storage.

Exact source/format matches may reuse an actually readable saved asset only when no request headers were supplied. Same-batch duplicate occurrences share one primary transfer; concurrent independent submissions are not guaranteed to coalesce. No raw URLs or request headers are persisted in the playlist index. Ambiguous source changes and conflicting pagination positions fail closed.

User-initiated manifest export records relative filenames, size and SHA-256 of accessible files, source fingerprints, and original positions. The current export supports one verified media folder; mixed folders or opaque providers fail explicitly. Reinstall restore requires the user to select the manifest and its corresponding folder. Exact relative filename, unique match, file size and SHA-256 must agree; missing or mismatched entries stay unavailable. Never infer older playlist order from filename or completion date. Recovery never copies, moves or deletes media files. Removing an occurrence from a playlist unlinks membership only and keeps the physical file, even for a sole reference, because SAF and MediaStore can refer to the same asset under different URIs. Standalone explicit deletion remains a separate action.

## Verification and remaining release gates

- Executed Python feed/download tests: 203 total, 202 passed, one skipped. Six focused playlist ordering, gap/duplicate and resumable combined-download cases passed. The two previously stale creator-follow fixtures were corrected to match the already-established provider-scoped identity contract, without relaxing production identity checks.
- Android regression tests cover ordering, shared membership, source changes, per-occurrence progress, duplicate transfer aliasing and format/auth isolation. Seven targeted Kotlin/Robolectric tests passed on the combined source (no failures/skips); debug and release Kotlin compilation passed, and release lint passed after the lint repairs. Actual device behavior still needs verification.
- The source also uses numbered filenames and a playlist-specific subfolder on MediaStore and writable SAF destinations; actual filesystem behavior still needs device verification. Mixed-directory portable export and robust simultaneous independent submission deduplication remain pending.
- Keep issue #185 open until required playback, restart/reinstall, scoped storage, removal and regression checks pass. No new APK, paid infrastructure, production migration or deployment is required for this source work.

## Native library mutation receipts and outbox (next update)

- Server-side receipts use migration 106 and the `MOBSTER_LIBRARY_OUTBOX_ENABLED` flag, off by default. Deploy and apply the migration before enabling the flag; the existing Android client stays compatible with disabled servers.
- The Android process binds a private no-backup outbox to the current account, API origin and restored authenticated session. A newly accepted or forgotten session invalidates the prior binding. WorkManager retries the same UUIDv4 for a queued explicit mutation; the server commits the receipt and write together. Pending writes are capped at 1,000 and expire after seven days (the server retains receipts for 30 days).
- Only supported public page or canonical Mobster references can enter this queue. No signed delivery grants, raw arbitrary source URLs, credentials, or ambiguous toggle commands are persisted. Unqualified legacy writes and immediate post actions retain their existing server-confirmed behavior and cannot overtake a pending durable replay. This slice does not yet provide optimistic offline social counters or durable comments/uploads.
- A successful authenticated library capability response enables the outbox, including a lightweight check on session restore; the capability is backend-controlled, not a new preference or frontend toggle. A failed request is not treated as a grant. Transient failures preserve the original mutation ID.
- Physical device testing of process death, connectivity transitions, real background scheduling, full account switching and real cloud data is a release gate, as is the production migration/deployment. The previously published beta is not changed by this source work.
