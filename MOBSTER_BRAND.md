# Mobster brand colour system

Canonical UI colour rule:
- Light mode: white backgrounds/surfaces, black text/icons, Mobster red accent.
- Dark mode: black backgrounds/surfaces, white text/icons, the same red accent.
- Brand red: #E5092A; white: #FFFFFF; black: #000000.
- Do not introduce grey, blue, green, or unrelated one-off UI colours.
- Use shared MobsterPalette tokens in VidzapTheme.kt. Opacity is permitted only for overlays/disabled states where necessary.
- Video imagery and provider artwork are content, not UI palette colours.
- Every new screen, component, button, icon, text, and state must follow this palette.


## UI audit rules
- Status badges, live labels, reactions, selected controls, error states and loading indicators use the same Mobster red accent, never a separate pink/yellow/blue/green palette.
- Video-player overlays may use translucent black behind white controls for legibility over arbitrary video content; these are contrast overlays, not app surfaces.
- Never hardcode muted grey or alternate charcoal/purple backgrounds. Use theme foreground/background tokens and opacity where hierarchy is needed.
- System/content artwork and video pixels are not Mobster UI colours.
