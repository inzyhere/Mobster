# Mobster social notification flow

## Research and decisions

- [YouTube notification guidance](https://support.google.com/youtube/answer/3382248): distinguish the durable activity inbox from push alerts; distinguish activity on one's content, replies, subscriptions. Notification taps route to the relevant video, comment or post.
- [Android notification anatomy and patterns](https://developer.android.com/develop/ui/compose/notifications): use native notification templates, small monochrome app icon, large actor avatar, time, meaningful action and tap destination. The system controls lock-screen visibility.
- [Android notification permission](https://developer.android.com/develop/ui/views/notifications/notification-permission): OS authorization is required on Android 13+; no app preference toggle is needed, and denial never disables the inbox.
- [FCM Android reception](https://firebase.google.com/docs/cloud-messaging/android/receive-messages) and [server HTTP v1](https://firebase.google.com/docs/cloud-messaging/send/v1-api): data-only opaque identifiers; resolve sensitive fields via authenticated Mobster API, not FCM payload. Short processing in the receiver; use bounded WorkManager for enrichment and images.
- Keep independent download/upload task state separate from social events. No self-social notifications. Actor and recipient differ; a user may receive more than one event when the actual action has multiple legitimate recipients.

## Recipient rules

| Event | Recipient and destination |
| --- | --- |
| Like/unlike | Creator, only active like, native post or standalone asset; unlike hides event. |
| Comment like | Comment author; exact approved comment. |
| Approved comment | Post creator; exact comment. Pending/rejected and own comments do not alert. |
| Approved reply | Explicit addressed comment author, or root author, exact child. Creator also notified if distinct. |
| Mention | Resolved active @username in approved native post/comment; email substrings excluded, maximum 20, no duplicate when same recipient gets reply/comment. |
| New follow | Followed account; actor profile opens. |
| In-app share | Explicit recipient who follows sender; recipient gets content notification, creator sees share event if different. External share chooser does not prove a share was sent and must not emit a fake event. |
| New publication | Existing follower fan-out after committed public eligible publication (native posts/standalone eligible public videos, audio and images). |
| Native live | Existing eligible followed creator room; actual room viewer if still live and viewer access enabled. |
| Own upload | Separate native progress/status notification for actual screen-scoped upload/publication operation. Taps reuse My uploads. Not a background-transfer guarantee. |

External subscriptions are not native account relationships. External providers' upload notices need a trustworthy provider change event and are not generated from feed impressions or guesses. Historical comment notices were stored at post scope; do not pretend they identify a precise historical comment.

## Components and privacy

- One owner-scoped PostgreSQL record and shared visibility rule for unread badge, inbox, detail and push authorization. New comment records retain exact reply target, and approval triggers create events in the same transaction. No historical backfill. Existing outbox dedup, binding, lease, expiry and invalid-token rules remain.
- Native row uses approved avatar asset grant, display name, @username, action, timestamp, read marker, dismiss/read actions and exact destination. Notification taps re-fetch by ID, including entries older than the first page; content and comments independently re-authorize access.
- Native push worker resolves details and approved avatar after checking current installation binding. Rechecks account, visibility and unread state before posting. Lock screen receives public generic text; no provider or auth secrets, no private payload. Foreground refresh avoids duplicate OS banners.
- A demand-driven in-process WSGI relay now drains existing publication/live queues and, if explicitly configured, native push outbox when the service receives real authenticated traffic. It does not create a paid worker, keep Render artificially awake, or guarantee timing when free service sleeps.
- Production activation is a separate gate: Firebase project must match APK messaging config; server ADC must possess narrowly scoped FCM send credentials, registration and delivery flags must be enabled, schema 105 must be applied after disposable rehearsal. The latest Render environment key inventory includes the FCM project, private service account and both flags, but no registered device or actual FCM receipt has been verified. A successful transport response is not a device delivery receipt. Verify at least two accounts on physical devices, background/process killed, permission, logout, blocked/withdrawn content, precise tap and duplicate behavior. No production credentials in source or APK.

No new APK until reviewed source is merged and the combined private signed build is approved. Source checks and disposable SQL are not a full Android compilation or device verification.


External Mobster discussion replies, comment likes and mentions use the same
recipient/actor/parent visibility checks and native outbox. Tapping those notices
opens the precise Mobster comment thread. The foreground and background OS
notification path uses the same opaque FCM envelope, authenticated details,
approved avatar and deduplication. The action options mark read or dismiss, or
open the relevant comments/post/profile/live room. Only confirmed in-app shares
emit a share notice; external share picker clicks do not imply a completed share.
