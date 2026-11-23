# Mobster product vision and social interaction model

## Product purpose

Mobster is a relationship- and collaboration-first social platform. It helps people build identities, friendships, communities and creative relationships, then turn those relationships into collaborations that can produce work none of the participants could create alone.

Mobster is not merely a media discovery app with social features attached. Discovery and media are ways for people to find each other, share interests, build trust and collaborate.

The platform should serve both established public figures and people with no existing audience: filmmakers, actors, writers, musicians, artists, developers, educators, independent creators, specialist communities and everyday users.

## Core product pillars

1. Identity: expressive profiles with clear user control, reputation earned through real participation, and safety/privacy settings.
2. Relationships: friendships, follows, private connections, mutual interests and meaningful interaction—not follower counts as the only measure of value.
3. Communities: spaces where people gather around interests, projects, disciplines, locations or shared goals, with clear moderation and membership controls.
4. Collaboration: help people find potential collaborators, communicate skills and interests, propose projects, form teams and credit contributions.
5. Media and conversation: discovery, feeds, live streams, text and audio posts support relationships and creative work rather than define the entire product.

## Collaboration as a first-class workflow

Design for collaboration between people regardless of fame or follower count. A hypothetical filmmaker-to-filmmaker collaboration (for example, James Cameron and Christopher Nolan) illustrates the ambition, not an endorsement or implied affiliation.

Potential future workflow, to be prioritized after core identity, social graph, communities and messaging are dependable:
- User-controlled collaboration interests, skills, roles, availability and project intent.
- Opt-in discovery of people and teams by skill, creative interest, community and project needs.
- Collaboration invitations with consent, clear context and anti-spam controls.
- Project spaces with roles, milestones, files/links, discussion and contribution attribution.
- Clear permissions, ownership, credit, rights and dispute processes.
- Public figures and private individuals receive the same baseline consent and safety protections; fame must not bypass invitation controls.

Do not expose private contact details or imply that a public figure is available for collaboration. No automated outreach or mass invitation feature without explicit user action and robust abuse controls.

## Live audience expression: Pulse (working name)

Pulse is a lightweight, real-time, aggregate audience-reaction layer for live streams. It lets viewers communicate how the stream is landing emotionally without flooding chat or targeting the creator with personal abuse.

Initial reaction vocabulary to evaluate:
- Positive: appreciate, laugh, excited.
- Neutral/constructive: curious, unsure, disagree.
- Negative: frustrated, disappointed.
- A playful, clearly metaphorical bonk/facepalm reaction may express "that was ridiculous" or "come on" without depicting or encouraging actual violence.

### Product and safety rules

- Show aggregate sentiment and reaction trends, not a public list of individual viewers who reacted negatively.
- Make participation voluntary; viewers can change or clear their current reaction.
- Use rate limits, per-account weighting safeguards, bot/spam detection and anomaly detection to reduce brigading.
- Do not let a single viewer generate unlimited reaction events.
- Give streamers controls to enable, disable, pause or hide Pulse, and choose whether it appears on screen.
- Do not let creators identify or retaliate against individual negative reactors through Pulse.
- Avoid presenting a small or unrepresentative sample as the opinion of the whole audience. Show sample size and context; suppress or label results when participation is too low.
- Keep Pulse separate from moderation reports. A negative reaction is feedback, not proof of misconduct and not a substitute for reporting threats, harassment or illegal content.
- Do not make Pulse a creator ranking, popularity score or monetization metric.
- Avoid violent imagery, threats, slurs and targeted insults in the reaction vocabulary. The playful metaphor must remain non-graphic and non-threatening.
- Provide accessible alternatives to emoji-only communication and support reduced-motion settings.

### Technical direction when prioritized

- Stream reaction events through a dedicated, bounded real-time service; do not write every tap as a permanent Firestore document.
- Aggregate in short time windows, enforce per-viewer rate limits, and publish coarse aggregate updates.
- Keep raw event retention minimal and privacy-reviewed; do not create a permanent viewer-by-viewer sentiment history.
- Separate aggregate Pulse metrics from organic recommendation, creator earnings and ad measurement systems.
- Design for high concurrency, reconnects, delayed events, stream end, replay and provider playback failures.
- Treat results as approximate live feedback, not a scientifically representative poll.

Pulse is a product concept and architectural reservation only. Do not implement it until the core live-stream and social foundations are stable and the interaction design is explicitly prioritized.

## Sequencing and boundaries

Current roadmap remains: backend foundation; authentication/accounts; profiles; discovery/feed/Shorts/playback/download/live; individual user personalization; social features and cross-platform clients; community-wide aggregate intelligence last.

Build the identity, relationship and community foundations so collaboration can be added without a rewrite. Collaboration workflows and Pulse are future capabilities, not a reason to delay core reliability.

Advertising and creator-platform monetization remain separately deferred in MOBSTER_PLATFORM_EXTENSIBILITY.md. Do not mix Pulse reactions with ad measurement or creator earnings. Do not implement ads, billing, subscriptions, payouts or creator monetization as part of this work.
