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

## Visual cohesion: native Android screens

Design each Android screen as one intentional composition, not as separate website sections assembled in a phone-sized column. Share the brand system across platforms without reproducing the web layout on Android.

- Align the main content, header and contextual controls on a shared grid. Use the approved theme surfaces, spacing and type hierarchy to connect them.
- Use cards, dividers and elevation only when they clarify a content boundary, interaction or hierarchy. Avoid putting every group in its own rounded panel.
- Integrate system insets, app bars and navigation into the screen composition. Keep scroll, touch feedback, Back and transitions predictable. Respect accessibility and reduced motion.
- Review the whole screen at phone size before reviewing individual components. Check it in Light and Dark and while scrolling or switching states. Ask: does this read as one screen, or as blocks pasted together?

## Intentional design: purpose before emphasis

- Define the one job of the screen before styling it. Keep content and actions that directly serve that job, and remove decorative or duplicated controls that compete with it. Keep essential actions discoverable.
- Don't make every icon extra bold. Choose icon weight, size and contrast according to role and state. Use lighter outline icons where they remain legible; reserve heavier treatment for a selected state or an action that genuinely needs emphasis. Preserve accessible contrast and touch targets even when the icon itself is visually quiet.
- Button size, fill and placement should reflect the action's priority. Use a compact text or quiet action for secondary controls. Reserve larger filled buttons for a clear primary action that needs that emphasis.
- Example: on Me, the profile and posts are the focus. Treat Edit profile as a compact secondary action rather than a large filled panel. Don't show a second oversized Upload video button when Create already provides the same route; retain a contextual upload entry only if it does a distinct job.

See [the hassle-free product rule](docs/MOBSTER_HASSLE_FREE_PRODUCT_RULE.md#native-android-visual-cohesion) for the Home and Player review example.

## Native task continuity: stay inside Mobster

An action should feel like a continuation of what the user was already doing, not a visit to a separate web page or a generic form. Use the same app surfaces, navigation conventions, typography and spacing throughout the task.

- Lead with the current object and identity when they orient the user: in upload details, show the chosen media and creator before editable details. Keep the essential input inline and clearly labeled. Use compact rows for optional settings and open a sheet or subview only when it helps complete that setting.
- Keep one primary action easy to find. Anchor it when the task calls for a persistent action; account for system and keyboard insets so it never covers a focused field or blocks progress.
- Preserve draft input, media selection and parent context when opening and closing a subview, showing the keyboard or returning with Back. Confirm only when the user would otherwise lose meaningful work.
- Scroll only the content that needs it, including when large text or the keyboard reduces space. Avoid repeated headings, stacks of boxed inputs, fixed-height panels and unrelated settings. Use the reference pattern without copying features that Mobster does not need.

## Implementation status
The centralized Android Compose theme now uses the approved surface and foreground tokens in the combined source review candidate. The floating bottom navigation and compact music player share background-only glass alpha (70% light / 74% dark opacity) with opaque controls and no foreground blur. Home and Music list content can scroll underneath with explicit tail clearance; fixed or unaudited screens retain their safe navigation padding. The expanded player stays opaque. This is the translucent low-cost fallback, not a real-time backdrop-blur claim. Full Android compilation and on-device light/dark, focus, scrolling, and navigation verification remain required; the temporary website and individual custom screens are not claimed migrated.
