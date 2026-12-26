# Android destination reuse and continuity

Owner revision, 26 December 2026: use one authoritative implementation per screen, reusable entry routes and lifecycle-safe state. The personal profile (Me) and a single visitor profile route use the same identity header and media grid. Visitor routes never render edit/upload/private-library actions, even when previewing the current account. Identity, authorization and API ownership checks remain on the server. Profile entry points from Home, Shorts, community, People search, follows and shared posts resolve to the same non-exported Activity. Opening a new profile while it is on top updates the bounded route stack; a repeated tap does not push a duplicate. Returning to the caller preserves its existing composition when Android keeps it alive.

## App-wide policy
- Main: one tab host with account-scoped SaveableStateHolder for every tab (Home, history, Shorts, Downloads, Settings, Me, community, notifications, About, catalogue, Music). Keep tab/return-route state and list anchors; do not retain offscreen players or in-flight mutation state.
- Profile: Me is the editable personal route. Other profile targets share the same visual component and one visitor host; no copied profile screens or recursive Activity class per caller.
- DiscoverySearch: one intent factory used by Home, Music and browser; keep category state and the existing result contract. Direct link analysis (SearchActivity) is a distinct workflow, never a substitute for discovery. Do not replay old search events just to simulate state retention.
- Catalogue: the Main destination and contextual search route already share StremioCatalogueScreen. Preserve type/query rather than duplicating the screen.
- Downloads, Watch History, library and settings: shared destinations, keep filters/scroll on return; persistent download records/preferences remain their existing authoritative stores.
- Browser: browser session with its own WebView history; retain non-sensitive view choice, not credentials/headers in saved state.
- Video: existing single video presentation/session and service; Shorts and Music have distinct ownership and controls. Never keep hidden players running merely to preserve UI state.
- Authentication: one account host. Do not save PIN, passwords, biometrics, passkey challenges, drafts or private tokens in UI instance state.
- SharedPost and ExtensionCapture: external link validation/hand-off only; reuse NativePostCard or analyzer; no extra screen implementation.
- Android can reclaim Activities or the entire process. Preserve bounded saveable route/scroll state and reconstruct repository data rather than forcing singleTask/singleInstance, retaining every View, storing private data in Bundles, or disabling lifecycle recreation globally.

## Verification gates
Compile, lint and run profile-route regressions. Device checks: repeated Home/Me/Music switches and Back; search a user/open profile from search/feed/Shorts/followers; repeated target and distinct target Back; visitor cannot edit/upload; logout/account switch drops prior state; Browse/Search/Download/Settings history; rotation/process recreation, background/foreground, and playback continuity. Configuration/state retention and native navigation are not considered verified until device checks.
