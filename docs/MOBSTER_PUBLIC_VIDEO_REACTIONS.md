# Mobster public video reactions

The native Watch, Shorts and currently playing Home video show Mobster likes and
comments, not third-party popularity. A real zero is displayed; an unverified
count stays unknown. No automatic request is made for every off-screen/feed card.

Native uploads use the existing viewer-filtered `feed_item_feedback` count.
External videos use migration 104's nullable canonical marker on the existing
account-scoped library reaction. Only a new explicit public reaction publishes
that marker. Previous private likes, dislikes, saved entries and watch history
are **not** backfilled or included in public counts. Unsupported/unadmitted
references remain private. One account may publish at most one like or dislike
per canonical external identity; changing the selection or removing it is
serialized by the existing account lock. The count endpoint reads only active,
viewer-visible public markers and approved comments with accessible roots;
it never creates a discussion or fetches an external provider.

Apply and verify migration 104 before deploying the new API and Android build.
The APK's confirmed library reaction revision refreshes the active count after
like, dislike or removal. Pending comments still need independent review.
