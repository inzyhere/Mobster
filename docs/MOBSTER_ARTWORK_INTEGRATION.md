# Mobster native artwork system

Source: owner-approved Mobster-Design-Pack.zip (SHA-256
40c36df1455cd87529e97894627e3d379d44484f68afd75ed6876a78d71dbf93).
All original ZIP checksums were verified before importing.

## Runtime

- The 229 supplied native vectors (including light/dark illustration layers),
  plus ten supplementary controls for existing semantics, are installed as
  Android resources. The original logo and brand palette are unchanged.
- `MbGlyph` resolves the canonical icon and selected artwork.
  `MobsterArtworkIcon` is the common Material-vector compatibility adapter:
  it preserves sizes, tint, content descriptions, hit targets and callbacks.
  Unknown vectors keep their original drawing rather than losing functionality.
- The shared floating navigation retains its five tab destinations, selection
  state, glass and animation; all five artworks use the new glyph family.
- Feed like/save actions use actual engagement state for the micro-animation.
  Existing independent player controls, the music mini-player layout/artwork
  and session ownership remain unchanged where previously explicitly approved.
- `MbScene` represents all eight decorative scenes. Empty search, offline
  empty results, downloads, notifications, locked profiles, playback errors,
  saved items and caught-up feed use existing states and recovery actions.
  Illustrations do not replace media, load actual content or alter permissions.
- `MbIllustration` selects the light/dark layer set and stops decorative loops
  when the lifecycle is not resumed or Android animations are disabled.
  `MbSwap` animates decorative state changes only; it never wraps players or
  navigation hosts. Existing route/sheet transitions and gestures stay intact.
- Adaptive launcher resources include the original M artwork and Android 13
  themed monochrome layer, without changing the app ID or notification icon.

## Validation and limitations

The source pack's native assets and resource references are checked independently.
Android compile, JVM/Robolectric tests and release lint must run against the exact
canonical source before a combined build. Physical-device assessment, including
RTL, large text, accessibility, 60/90/120 Hz UI performance, and light/dark,
is still necessary. The preview, fonts, promotional 3D assets and silent MP4
are not bundled in the app as runtime resources. No backend, deployment,
feature activation, or APK publication is part of this design-only change.
