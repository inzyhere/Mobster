# Mobster visual system

This document is the implementation contract for Mobster's Android UI. It prevents drift into generic dashboard or web-template patterns.

## Product direction

Mobster is a native Android, editorial media experience — not a dashboard. Content and playback lead; navigation and controls stay quiet and predictable. Use native Android interaction patterns and Compose/Material 3 primitives without allowing default Material styling to become the visual identity.

## Locked foundation

- Preserve Palette 01: warm ivory and parchment, espresso and charcoal, with restrained antique brass and muted oxblood accents.
- Preserve both light and dark appearance modes and the user's selected mode.
- Keep the app lightweight and smooth. Avoid decorative gradients, large shadows, excessive blur, and motion that competes with playback.
- Prefer clear hierarchy and usable touch targets over decorative card layouts.
- Do not introduce cool white/blue-grey surfaces, bright default-red accents, or a card-everything dashboard.

## Tokens

Implemented in `MobsterDesignSystem.kt` and `VidzapTheme.kt`.

| Token | Value | Use |
|---|---:|---|
| Spacing | 4 / 8 / 12 / 16 / 20 / 24 / 32 dp | Consistent rhythm |
| Control corner | 10 dp | Search fields, buttons, compact controls |
| Card corner | 12 dp | Media and content groupings |
| Panel corner | 14 dp | Larger grouped surfaces |
| Sheet corner | 22 dp | Bottom sheets and modal surfaces |
| Minimum touch target | 48 dp | Interactive controls |

Display typography uses a restrained serif treatment for editorial page titles. Reading text, metadata, navigation and controls remain sans-serif.

## Navigation

- Home, Shorts, Downloads, Settings and Me are the five primary destinations.
- Shorts is immersive and hides the main destination bar while active.
- Selection is indicated through a compact icon surface and label, not a large floating pill.
- Back behaviour remains Android-native: return to the previous in-app destination before backgrounding Home.

## Screen principles

### Home / Discover
- Start with a clear Mobster identity, one editorial page title and one search entry point.
- Make the video thumbnail the primary visual object; use 16:9 media, concise title and creator/platform metadata.
- Show useful duration and source labels on the thumbnail.
- Keep high-frequency actions visible; move secondary actions into an overflow menu.
- Keep category selection compact and visually distinct from content cards.
- Preserve the automatic `popular videos` discovery query when Home first loads.

### Shorts
- Preserve edge-to-edge, vertical, immersive playback.
- Keep controls legible and reachable without obscuring the video.
- Treat playback, audio, captions and gesture reliability as product requirements, not decoration.

### Downloads
- Prioritize state, progress, speed, ETA, queue blockers and recovery actions.
- Separate torrent transfers, background jobs and saved files with clear section hierarchy.
- Avoid decorative status cards; use restrained surfaces only where they clarify grouping.

### Browser
- Keep the address/search field, navigation and media actions in predictable Android locations.
- Use edge-to-edge layout with correct system-bar contrast.
- Detected media actions should be obvious but not cover page content.

### Library / Settings
- Use native preference rows, clear section labels and compact grouping.
- Avoid turning every setting into a separate card.
- Keep account, privacy, storage and background behaviour explanations readable and explicit.

## Accessibility and motion

- Interactive controls must meet or exceed 48 dp touch targets.
- Use meaningful content descriptions for icon-only actions.
- Maintain readable contrast in both appearance modes.
- Respect system font scaling; avoid fixed-height text containers.
- Use motion only to communicate state or navigation. Playback and scrolling performance take priority.

## Review checklist

Before calling a UI change complete, review every primary screen plus loading, empty, error, modal and fullscreen states. Check both light and dark appearance, narrow phones, large text, keyboard visibility, gesture navigation and real device playback. A source commit is not a substitute for a successful Android build or device test.
