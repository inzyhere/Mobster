# Mobster Master Rules

Build Mobster for millions of ordinary users. Evaluate decisions from their perspective and use the product judgment expected from Google, Apple, Meta, Netflix, and YouTube.

## Product philosophy

- Prioritize convenience, simplicity, reliability, performance, and user experience.
- Avoid unnecessary features, settings, buttons, and complexity. Keep implementation details out of the user experience.
- Deliver functional features. Exclude prototypes, placeholders, and fake-data simulations from the product.

## Budget and infrastructure

- The total budget is ₹0. Use free APIs and infrastructure. Exclude dependencies that require future payment and reliance on Render's limited free tier.
- Preserve performance, scalability, and storage capacity when choosing infrastructure. Validate the architecture before integrating it.
- Avoid consuming users' battery, mobile data, storage, or computing resources without their knowledge.

## Engineering

- Use one Mobster platform, one identity per account, and one backend ecosystem. Share the backend across Android, iOS, web, and administration.
- Keep the architecture modular and decoupled so components can be replaced. Avoid duplicate databases and services.
- Keep core business logic outside the Android UI so other clients can use it.
- Reuse suitable, license-compatible open-source implementations.
- Isolate service failures from unrelated features and design for growth beyond current usage.

## User experience

- Use a minimal, modern, polished design with consistent typography, spacing, and visual hierarchy.
- Make navigation intuitive and interactions fast and responsive. Keep animations smooth within performance limits.
- Provide loading, empty, error, and success states. Fully support Light, Dark, and System themes.
- Omit unnecessary decoration and technical explanations.

## GitHub and development

- Work directly in the Mobster repository. Inspect the existing implementation before writing replacements.
- Preserve approved work, valuable code, and commit history. Use non-destructive Git operations. Review merges and rollbacks deliberately and resolve conflicts explicitly.
- Verify that an implementation exists before reporting it. Report test passes only when verified.
- Edit the GitHub repository directly. Use a disposable local clone to test, compile, and build. Deliver the verified APK and remove the disposable checkout afterward.
- Obtain explicit permission before building an APK.
- Continue authorized implementation without waiting for repeated prompts to proceed.

## Authentication

- Keep authentication decoupled from the rest of the platform. Assign every account a permanent, Mobster-owned UUID and store authentication identities separately from editable profiles.
- Use passkeys and support multiple passkeys per account. Offer an optional password secured with Argon2id.
- Exclude Firebase Auth, Neon Managed Auth, Google Sign-in, phone OTP, email OTP, and magic links from the authentication design.
- Generate a temporary username automatically. Support claiming a username, checking availability, and suggesting alternatives.
- Preserve account ownership during migration. Keep editable email addresses and phone numbers out of account matching.
- Prevent removal of the last authentication method. Require additional authentication for sensitive changes and revoke sessions when credentials change.

## Search and discovery

- Treat web search as a core Mobster feature. Support internet-wide discovery across providers without a fixed provider list.
- Maintain Mobster's own search directory and listing system. Exclude embedded Google search interfaces and avoid relying on unreliable public APIs as permanent infrastructure.
- Preserve search quality under the ₹0 budget. Keep search failures isolated from playback, downloads, and authentication.

## Playback and platform

- Provide one Mobster player experience. Share player controls and use provider-specific playback engines where needed.
- Preserve working playback and downloads. Integrate UDM capabilities into Mobster while keeping a single ecosystem and avoiding duplicate user accounts.
