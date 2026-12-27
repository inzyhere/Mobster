# Android permission setup

Normal media discovery, playback, and user-initiated sharing do not require Accessibility or notification-listener access. Share a link from another app to Mobster, or copy a public media link and open Mobster. Provider and playback restrictions still apply.

Android owns the grants for app notifications, accessibility, media-session notification access, and background execution. In particular, Android 13+ can restrict special access for downloaded or sideloaded applications. The application cannot make an Android security denial disappear or enable these settings itself. [Android's restricted-settings guidance](https://support.google.com/android/answer/12623953) explains the platform restriction.

Mobster's optional permission setup and Settings screen:
- Request ordinary notification permission through the native permission prompt when appropriate; after a suppressed prompt or an app-level block, open Android's official app-notification settings instead of requesting repeatedly.
- Open the documented accessibility Settings action only when a user explicitly asks to review or opt into detection. The automatic-detection preference is enabled only after the service's actual system grant is observed and the disclosure is accepted. Disabled/revoked access is reflected after returning to the app.
- Open the documented, component-specific notification-listener settings on Android 11+, falling back to the official listener list when an OEM does not implement the detail action.
- Provide a no-special-access path and allow users to skip setup. Keep camera and microphone prompts at their existing feature-specific entry points; no additional special access is requested.

## Verification

Source and JVM test contracts cover disabled, enabled, denied, and revoked access, notification request decisions, official settings intents, and share-link routing. A physical Android 13+ sideloaded device must still be tested: dismiss the system denial, return to Mobster, confirm detection remains off, verify Share → Mobster works without accessibility, and grant/deny normal notification permission through the app. Also verify revocation from Android Settings after enabling optional access and the notification-listener settings fallback on the target OEM. No permission workaround is part of the release.
