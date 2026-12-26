# Mobster — hassle-free product rule

**Status:** Owner-approved product direction, 15 December 2026. Binding for future design and implementation. Existing code has not yet been redesigned by this documentation change.

## Principle

Make Mobster as hassle-free as possible. Keep Mobster neat, clean and minimal. A user should not need to navigate two, three, four or five dedicated feeds to discover relevant content. Choose contextual placement intelligently; complexity belongs in the architecture, not the interface.

## Product direction

| User intent | Recommended placement |
| --- | --- |
| Discover relevant content | Existing mixed Home experience, ranked from interests, following, subscriptions, feedback and freshness |
| Swipe through quick, immersive content | A single vertical mixed experience for Shorts, eligible live broadcasts with Pulse, and image posts/carousels |
| Experience a live moment | Pulse in the active live item, using the same stream-scoped realtime delivery |
| Follow or subscribe | Contextual creator action on a card, profile or player; native and external relationships stored by Mobster |
| Manage relationships | Existing account/library workflow, not another discovery feed |
| Listen to music | Audio-focused player and queue; retain a distinct listening entry point only where it reduces friction |
| Find, create, or manage content | Search, contextual creation, and existing account/library entry points |

These are placement decisions, not a fixed bottom-navigation layout or a mandate to duplicate every item across Home and the vertical experience. Evaluate the current routes and consolidate redundant ones. Preserve any useful capability of a removed destination through an appropriate existing entry point.

## Discovery and delivery

- Home is a mixed personalized sequence of eligible video, Shorts, live, image, text and audio content. Use meaningful watch time and completion, interaction behaviour, interests, follows/subscriptions, freshness and explicit negative feedback to rank candidates together. Do not force equal media quotas or fixed insertion slots. Do not optimize for raw screen time alone; an impression is not a watch and Pulse expressions remain excluded.
- One shared recommendation system and content identity model. Internal retrieval lanes may vary by media format without creating additional user-facing feeds.
- Followed native creators and Mobster-owned external subscriptions affect retrieval and ranking alongside exploration and other user interests. Do not create a dedicated Following feed by default.
- Render each item with its own correct controls: video playback, live playback with Pulse, image swiping, or audio controls. Do not show irrelevant controls or force content into an inappropriate player.
- Keep pagination, deduplication, eligibility, lifecycle handling and prefetch budgets consistent. Avoid multiple simultaneous players or unnecessary network work.
- Pulse remains ephemeral, live-only and excluded from ranking; no fabricated audience activity or individual reaction push spam.
- Notifications are default-on for meaningful events and respect operating-system permissions; no in-app category preferences UI.
- Keep dark/light/system themes, accessibility, reduced motion, predictable navigation and persistent playback working. Do not hide essential safety and privacy controls.

## Native Android visual cohesion

A Mobster Android screen should feel like one coherent surface. Group related elements through proximity, alignment, spacing and hierarchy before adding containers. Give each screen a clear primary task. Avoid standalone banners, unnecessary backgrounds, or nested cards that make the user feel like they are scrolling through a web page. Cards remain appropriate when they make an individual content item easier to distinguish or use.

Review Home and Player as a flow: search, interest chips and feed should read as parts of the same screen. Open a video, use the current video/Shorts navigation and supported minimize interaction from [the player contract](MOBSTER_PLAYER_MOTION.md), then return to the same feed position without a jarring layout change or loss of playback context. Judge both the screenshot and the interaction on Android. Follow the [Mobster brand kit](../MOBSTER_BRAND.md#visual-cohesion-native-android-screens); this is a review requirement, not a claim that the current app passes it.

## Intentional screen design

Before approving a mockup or implementation, name the screen's primary job in one sentence. Each visible element must help with that job or with essential navigation; remove the rest, including redundant ways to reach the same action. Secondary actions should not compete with content. For example, keep Edit profile quiet and compact on Me, and don't duplicate Create with another large upload button. Vary icon weight with hierarchy and state instead of making all icons extra bold. Keep legibility and accessible touch targets. See [the brand kit](../MOBSTER_BRAND.md#intentional-design-purpose-before-emphasis) for the visual rules.

## Stay in the app during a task

For upload, editing, search and similar flows, keep the content or identity that gives the action meaning. Edit essential details inline; put optional choices in contextual rows, compact sheets or focused subviews. Keep one primary action reachable without hiding the active field. On Android, test the flow with the keyboard open, with large text, and after opening an optional setting and returning with Back. The selected object, draft values and source context should still be there. Scroll only what needs more room. See the [brand kit](../MOBSTER_BRAND.md#native-task-continuity-stay-inside-mobster).

## Acceptance checklist

- Can users find and consume content without understanding its provider, format or internal backend lane?
- Does a proposed new tab/feed reduce meaningful user effort compared with contextual placement? If not, do not add it.
- Is the interface visually consistent, with only relevant actions and no duplicated navigation?
- Do live, image and recorded-video items behave appropriately in the same swipe experience?
- Does switching between content types preserve playback lifecycle, accessibility, ranking and performance?
- Have existing useful capabilities been preserved, actual implementation verified and device behavior tested?

- Apply the cold-start, session-adaptation and query-first search principles from the supplied algorithm guides to Mobster-controlled ranking only; do not add new feed destinations or override external provider search operations.

## Engineering gate before every change

Audit the canonical implementation and its dependencies, including overlapping frontend/backend behavior, API contracts, database ownership, lifecycle, ranking, and events. Fix genuine defects and duplication first. Reuse one authoritative implementation rather than creating parallel paths. Preserve functionality when removing obsolete code; verify affected callers and tests. State audit scope and unverified checks explicitly.

## Work order

1. Audit the existing routes, tabs, feed composition and duplicated controls.
2. Reuse the existing shared ranking and subscription foundation. Do not pursue a new dedicated Following feed.
3. Consolidate content presentation and lifecycle incrementally, with a mixed vertical feed and contextual live/Pulse/image rendering.
4. Continue external creator publication detection and meaningful notification delivery using the Mobster-owned subscription graph.
5. Verify migrations, compilation, regressions, accessibility and device performance before production rollout.

This rule supersedes conflicting older navigation proposals. Do not interpret it as permission to remove working features without preserving their functionality or to activate unapproved infrastructure, deploy production, or build an APK.
