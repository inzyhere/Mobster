# Mobster visual system

This document is the implementation contract for Mobster's Android UI. It prevents drift into generic dashboard or web-template patterns.

## Product direction

Mobster is a native Android, editorial media experience — not a dashboard. Content and playback lead; navigation and controls stay quiet and predictable. Use native Android interaction patterns and Compose/Material 3 primitives without allowing default Material styling to become the visual identity.

## Locked foundation

- Preserve Palette 01: warm ivory and parchment, espresso and charcoal, with restrained antique brass and muted oxblood accents.
- Preserve both light and dark appearance modes and the user's selected mode.
- Keep screen canvases flat and quiet. Apply feather-soft shadows only to individual content cards and grouped panels; never add a shadow to the whole screen.
- Use restrained translucent/frosted treatment only on floating controls such as the bottom navigation. Avoid heavy blur, gradients, glossy overlays, and motion that competes with playback.
- Keep thumbnails flat and unshadowed inside unified media cards; place elevation on the card surface, not on the image itself.
- Preserve generous breathing room, clear hierarchy and accessible touch targets. Do not turn every row into a separate card.
- Do not introduce cool white/blue-grey surfaces, bright default-red accents, or a card-everything dashboard.

## Tokens

Implemented in `MobsterDesignSystem.kt` and `VidzapTheme.kt`.

| Token | Value | Use |
|---|---:|---|
| Spacing | 4 / 8 / 12 / 16 / 20 / 24 / 32 dp | Consistent rhythm |
| Control corner | 14 dp | Search fields, buttons, compact controls |
| Card corner | 18 dp | Media and content groupings |
| Panel corner | 22 dp | Larger grouped surfaces |
| Sheet corner | 28 dp | Bottom sheets and modal surfaces |
| Minimum touch target | 48 dp | Interactive controls |

Display typography uses a restrained serif treatment for editorial page titles. Reading text, metadata, navigation and controls remain sans-serif.

## Navigation

- Home, Shorts, Downloads and Settings are the four primary destinations.
- Account and personal library are opened from the Account card at the top of Settings, not a fifth navigation destination.
- Shorts is immersive and hides the main destination bar while active.
- Use a floating, translucent pill with a restrained shadow; keep the selected destination clearly highlighted.
- Back behaviour remains Android-native: return to the previous in-app destination before backgrounding Home.

## Screen principles

### Home / Trending
- Start with Mobster identity, a prominent Trending title and a Search icon; keep the search field capsule-shaped and softly inset.
- Use one unified, softly elevated media card: flat 16:9 thumbnail first, then "Playing in…" status, title and creator/view/time metadata.
- Keep the six high-frequency actions visible: Like, Dislike, Save, Download, Share and Copy. Secondary actions may remain in overflow.
- Let the next card peek into view so the feed reads as continuous, not as a stack of isolated pages.
- Keep category selection compact and visually distinct from content cards.
- Preserve the automatic `popular videos` discovery query when Home first loads.

### Shorts
- Preserve edge-to-edge, vertical, immersive playback.
- Keep controls legible and reachable without obscuring the video.
- Treat playback, audio, captions and gesture reliability as product requirements, not decoration.

### Downloads
- Use spacious, softly elevated horizontal cards with a thumbnail, title, percentage, speed/size status and useful recovery actions.
- Keep progress and transfer state legible without decorative borders; use small pill-shaped actions for Play, Share and Info where supported.
- Separate torrent transfers, background jobs and saved files with clear section hierarchy.

### Browser
- Keep the address/search field, navigation and media actions in predictable Android locations.
- Use edge-to-edge layout with correct system-bar contrast.
- Detected media actions should be obvious but not cover page content.

### Settings / Account
- Put a prominent Account card first, linking to the user's profile, saved library and YouTube account.
- Group General, Appearance, Language, Downloads, Help & Support and About into spacious rounded panels.
- Make the Light/Dark appearance switch directly visible and immediately operable.
- Keep rows borderless within their group; do not split every preference into its own floating card.

## Accessibility and motion

- Interactive controls must meet or exceed 48 dp touch targets.
- Use meaningful content descriptions for icon-only actions.
- Maintain readable contrast in both appearance modes.
- Respect system font scaling; avoid fixed-height text containers.
- Use motion only to communicate state or navigation. Playback and scrolling performance take priority.

## Review checklist

Before calling a UI change complete, review every primary screen plus loading, empty, error, modal and fullscreen states. Check both light and dark appearance, narrow phones, large text, keyboard visibility, gesture navigation and real device playback. A source commit is not a substitute for a successful Android build or device test.
