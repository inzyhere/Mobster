# Beta 1 device regressions, 27 December 2026

Base: released-source commit `25626d778e8d7da561a19f089d2daf34431e7c6e`.
Source-only correction; no transport, production deployment or APK build.

- **Signup:** backend logs show a cold start before the beta owner's initial email send, then accepted delivery despite an app error message. A warm retry later verified the email and successfully registered a passkey. An exact device exception was not captured. The signup client now has a scoped bounded longer read budget, preserves a possibly delivered challenge after an ambiguous response, and does not replay an OTP send automatically. Rate limits and the OTP/ticket security contract remain unchanged.
- **Native discovery:** provider metadata may be discoverable even when no authorized native stream exists. Home and search label known unavailable sources before launch, prevent unavailable watch-start events and downloads from those cards, and exclude known unsupported sources from autoplay candidates. Preserve discovery visibility. Do not bypass source access or introduce an embedded player.
- **Expanded video:** cinema-aspect media previously resized the entire portrait watch viewport and crowded controls. Keep at least the normal 16:9 viewport for wide videos, subject to current window bounds. Preserve Media3 FIT (no stretch), fullscreen and source-shaped mini-player.

Local checks on this source candidate: 11 Kotlin/JUnit tests, 40 Python source/format/range contract tests, 205 backend tests passed (3 database-dependent tests skipped), and zero syntax errors across the 14 changed Kotlin files. Full Android compilation, real-device validation, public GIF access, and cross-device live/update verification remain separate gates.
