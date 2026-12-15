# Mixed vertical feed implementation checkpoint

This slice extends the existing main Shorts pager rather than adding a new feed.
Search-launched Shorts retain their scoped clip-only list. Main discovery obtains
native images via the ranked Home API and eligible native rooms via the live
API in bounded, independent metadata requests. Candidate rows are ranked together
with short clips; only the settled eligible page mounts native images or live
playback. The existing image carousel, reactions and live Pulse renderer are
reused. Live rooms and private image references are excluded from disk restore;
live status and playback access remain governed by the existing native gates.
No Pulse expression is used by ranking or converted to push notifications.

Current limits: only native image/live candidates are mixed in this slice. The
existing Community route remains temporarily available for external live and
room-browsing functionality until equivalent contextual access is available.
No new user-facing feed was added. Full external live integration, removal of
redundant navigation, lifecycle/device testing and performance measurements
remain pending. This is source implementation, not production validation.

## External live and navigation consolidation

The main cursor-backed swipe discovery request shares the existing live provider lanes and candidate ranking with clips. Provider-declared current live metadata is required and expired live cards cannot start a new session without fresh discovery. Pulse uses the existing provider-qualified stream identity and server verification. Search Shorts remain clip-only. The separate periodic clip staging request and its banner are removed from Discover: automatic cursor lookahead is the single replenishment path. Swiping away after watching no longer records a negative skip merely because a user moved on. Home no longer force-inserts content at fixed positions. The standalone Community route is removed from primary navigation; legacy tab 6 opens Discover. Upcoming/native room browsing is contextual in Live search, while Create → Live retains the studio. Main Discover retains bottom navigation, and the automatic-scroll switch and automatic advance are removed. Native and external live gates remain in force. Runtime verification pending.
