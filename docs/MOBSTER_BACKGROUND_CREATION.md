# Background creation and publication

## Research and product decision (26 December 2026)

Official YouTube Android instructions distinguish selection/recording, details, and
upload/publication; closing before finishing details leaves a draft, while
checks can run in the background. Posts use the Create action, then a composer
with text and optional media (up to ten images). Mobile live uses Create → Live →
details/settings and preview → Go live → Finish. Unlike YouTube's usual archive,
Mobster's requested live experience must be ephemeral: no recording, downloadable
replay, or published video left by the stream.

Sources:
- [Upload YouTube videos on Android](https://support.google.com/youtube/answer/57407?co=GENIE.Platform%3DAndroid)
- [Create a YouTube post on Android](https://support.google.com/youtube/answer/7124474?co=GENIE.Platform%3DAndroid)
- [Create a mobile live stream](https://support.google.com/youtube/answer/9228390)
- [Android data transfer background task choices](https://developer.android.com/develop/background-work/background-tasks/data-transfer-options)
- [Android user-initiated data transfer jobs](https://developer.android.com/develop/background-work/background-tasks/uidt)

Mobster retains its native UI and the existing Create destinations. It must not
make the user wait in the editor after the durable submission is accepted.
Unsubmitted drafts are distinct from a submitted job. Transfer and publication
are distinct: 100% bytes sent is not publication. A server-confirmed result is
necessary; errors, network reconnect, cancel/retry, and ownership fences must
not invent completion. Android's background restrictions, process termination,
force-stop and unavailable storage still apply; never promise uninterrupted
transmission or indefinite background execution.

For posts, the existing API accepts only already published, owned, available,
rights-cleared and moderated catalogue assets. The composer retains the existing
library picker and supports device files under the platform storage policy.
Before submitting new files it discloses that they enter the user's **public
uploads** and may remain if the following post fails or is cancelled. The user
must explicitly attest publication rights. This existing public catalogue
contract avoids silently treating a private/draft asset as public. BYOS media
already published in My uploads can still be selected. Direct new device
attachments currently use the platform upload policy. No user auth credentials
or provider bearer upload grants should be placed in a journal. A stable job ID
is the post idempotency key and a stable local-file ID is the upload idempotency
basis, including after retry.

Validation: text, one video or one audio or up to ten images; no duplicate
attachment IDs; no mixture of audio/video with other files. After enqueue,
return to the originating destination or My posts, show queue progress in My
uploads, and refresh the actual feed upon confirmed publication. The existing
moderation and ownership policy remains authoritative.

Device validation: queue two videos, navigate Home/Music/Me, background the app,
reopen, verify progress and server publication; retry after disconnect and app
restart; switch accounts during upload; cancel before and during transfer;
post text, existing attachment, direct gallery video/audio/image carousel; confirm
public uploads disclosure, no duplicate posts on retry, and notification tap/retry.
Test local synthetic media; do not fetch copyrighted music.

## Implementation details

MobsterBackgroundUploads persists one account-scoped journal entry per file or
post before scheduling WorkManager. On restore or sign-in the app reconciles
queued jobs, including older explicitly consented auto-publication requests.
Platform uploads retain their initial SHA-256 in the journal, revalidate bytes
before finalizing and retry the direct PUT from the beginning if interrupted.
Creator BYOS retains a stable multipart upload ID/fingerprint and supports
completed-part recovery. No claim of byte-range resume for direct PUT. The app
uses data-sync foreground progress for transfer jobs; if Android denies long
foreground execution it retries boundedly and exposes a retry action rather than
pretending upload succeeded. The account, session generation and worker
attempt fence publication; a cancel racing an already accepted server request
may require checking My uploads. Public attachments already uploaded are not
silently withdrawn on a failed post. A successful queue receipt does not retain
post body, device URI, cover bytes or file fingerprint. Source URI grants may be
shared with other pending/legacy uploads, so they are not blindly revoked.

Music Add details now supports optional square cover artwork, with preview and
remove/change; video retains 16:9 thumbnails. The common API accepts the existing
bounded JPEG field with strict media-specific aspect validation. Authenticated
music discovery, library and playlists receive only authorized public artwork;
player metadata uses that thumbnail. The database table is shared under the
existing size/capacity and public asset eligibility rules, so no artwork schema
migration is needed.

The separate ephemeral-camera Live implementation and operational gates are
documented in MOBSTER_EPHEMERAL_CAMERA_LIVE.md. It requires migration 101 and a
real authorized streaming host; a disabled pilot is not evidence of live
streaming capability.
