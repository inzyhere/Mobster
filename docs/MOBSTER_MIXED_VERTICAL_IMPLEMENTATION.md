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
