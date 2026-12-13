# Mobster UI standard (maintainer-approved)

Use icon + text + optional trailing chevron for actionable menu rows. Prefer MobsterListRow, MobsterSectionCard, MobsterBackAction and MobsterSpacing tokens. Use one thin outlined rounded card for related rows rather than a separate colored tile for every action. No decorative gray-filled panels, random colored backgrounds, heavy shadows, redundant headings, or unnecessary copy.

Light mode: white surfaces, black text/icons, Mobster red for selection and primary actions. Dark mode: black surfaces, white text/icons, same brand red. Derive colors from the current app theme. Preserve readable contrast, 48dp minimum touch targets, meaningful accessibility labels, errors, permission disclosures, confirmations, progress and disabled/selected states.

Keep actual thumbnails, album artwork, video content, skeleton indicators and required provider-controlled surfaces where functional. Do not remove functionality or security checks in a visual cleanup. Apply to all applicable new screens and migrate existing screens incrementally; verify both themes and large font settings on a real device before declaring a screen complete.
