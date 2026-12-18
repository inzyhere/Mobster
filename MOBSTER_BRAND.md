# Mobster brand and UI design system

## Brand identity
- Mobster; brand red #E5092A, brand white #FFFFFF, brand black #000000.
- Preserve original vector logo in app/src/main/res/drawable/ic_mobster.xml: white stylized M on #FA233B, 108 × 108 viewport. Logo red differs from UI accent.
- No invented taglines, brand promises, extra accent colors or custom fonts without owner approval.

## Owner-approved UI palette (December 16–17, 2026)
Supersedes previous pure-black/pure-white UI surface rules.

| Token | Dark | Light |
| --- | --- | --- |
| Complete background | #0C0F14 | #FFFFFF |
| Button and element backgrounds | #2B3036 | #F1F2F6 |
| Icons | #F5F5F5 | #1E1E1E |

Brand red remains the only accent, including status badges, live labels, reactions, selected controls, error states and loading indicators. Use centralized MobsterPalette tokens in VidzapTheme.kt and equivalent web tokens. No unrelated accent colors. Opacity and contrast overlays are allowed where needed; video pixels and provider artwork are content, not UI colors.

## Typography and shapes
Retain native system SansSerif. Existing display 34–38 sp bold; headings 20–30 sp bold/semibold; titles 14–20 sp medium/semibold; body 12–16 sp regular; labels 11 sp medium. Existing corner radii 5, 8, 10, 14, 22 dp.

## Design and maintenance rules
- Maintain consistency across Android and web, all screens, components and states.
- Make video thumbnails, video and music preview/playback the focal point and visual emphasis.
- Use whitespace to neutralize clutter.
- Maintain visual hierarchy; use bold fonts for titles, post captions, lives and pulses.
- Use consistent alignment, proximity and a grid system.
- Use symmetrical balance and proportion according to UI/UX requirements.
- Create and use Figma designs and illustrations aligned with the design system.
- Audit existing code before UI changes and avoid overlapping or inconsistent styles.

## Implementation status
This is the approved design target. Existing app theme and temporary website have not yet been migrated to these values. No Figma artifact is claimed to exist as part of this documentation update.
