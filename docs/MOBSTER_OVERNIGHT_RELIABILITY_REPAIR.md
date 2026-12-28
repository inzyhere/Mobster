# Mobster reliability repair: downloads, profile, uploads, viewing and ownership

## Audit and implementation plan

This is a single candidate, not a new parallel architecture. The December 29 user reports were checked against the repository and the observed screens and recording. Prefer shared native entry points and existing API/DB/storage contracts.

| Flow | Finding | Repair and verification target |
|---|---|---|
| Downloads | Concurrent enqueues generated separate directories; restart could REPLACE valid active work; OS interruption wrote an explicit pause marker. | Serialize admission and deduplicate the same active source/format/owner/playlist position; retain resumable fragments and use a separate OS checkpoint marker. Retain explicit Pause/Cancel precedence. Test duplicate, queued, interrupted, failed and resumed flows. |
| Notifications | Foreground and fallback progress could survive terminal state; progress lacked a Downloads click intent. | Use one progress notification per job, cancel on terminal/OS stop, issue one completed/failure notification, route tap into the authoritative Downloads destination. Explicit Open remains separate. |
| Profile | Owner could open a separate public-profile screen of the same account; mixed media lists were confusing. | Route self links to the retained Me profile; share classified tab and paging logic for self and visitor, enforce viewer/owner access server-side, preserve scroll and account boundaries. Posts also includes long video content. |
| Avatar | A rejected JPEG upload used metadata that the strict verifier denied; retry reused a terminal session. | Create a normalized opaque sRGB 256px JPEG with no metadata. Keep server-side strict validation; use a fresh session only after confirmed terminal rejection; preserve ambiguous in-flight idempotency. |
| Upload previews | Large published video exceeded the existing small relay limit and had no derived poster. | Generate bounded optional local video poster before upload; keep publication independent of artwork failure. Existing targeted owner-authorized thumbnail fallback has strict size/time/resource limits; test with generated silent content. |
| Player continuity | The staged app's visible provider surface was destroyed on minimization; the clipboard sheet could interrupt a watch transition. | Retain visible surface across size changes, avoid covered/hidden playback; keep native music/player state separate. Do not bypass protected source delivery; native playback/download of verified public-domain publisher copies stays supported. |
| Owner delete | Some surfaces did not offer owner actions, and a non-owner comment delete could be treated as a successful no-op. | Shared confirmation action and server-side ownership checked against authenticated account; content tombstones, fresh grant revocation, idempotent repeat requests and cache invalidation. Independent asset retention is deliberate: no destructive storage cascade. |

## End-to-end gates

1. Apply the fixes against the current canonical source and the exact staged beta, preserving unrelated branches and UI.
2. Validate download synthetic range/byte integrity, JPEG normalization, database ownership/authorization and profile visibility, notification routing, compact player lifecycle, Kotlin/Java compilation and Android regressions. Test media belongs to the fixtures, never third-party protected content.
3. Review the combined changes and merge the canonical source. Any additive backend endpoints must be backward-compatible and deployed before a new APK depends on them.
4. In one authorized build workflow, run source and backend tests (disposable PostgreSQL), Android JVM tests, release lint, then assemble/sign with the registered owner key. Verify archive, alignment, package, signer and checksum. No separate APK per patch.
5. Deliver the direct signed APK and a maintenance report pinned to the actual built commit. Clearly distinguish automated checks from actual handset, production upload and playback tests. Never promise provider availability on the basis of mocks.

## Runtime limits

Notification permissions remain Android-controlled. Network interruption, device force-stop and the OS's background policy cannot guarantee continuous execution; resumable jobs recover within supported WorkManager semantics. Provider playback uses only supported visible playback surfaces or independently authorized native media. Previously issued signed URLs may last until their short expiry; source tombstones block fresh grants. Physical device validation remains essential for gesture/rotation, notification taps, actual uploads, player continuity, and user-visible cache state.
