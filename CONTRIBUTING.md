# Contributing to Mobster (pre-publication)

Mobster is currently private. External contributions are not yet open. This guide describes the intended process after the owner approves publication and establishes a private CLA assent process. The owner has adopted [LICENSE](LICENSE) and [CLA.md](CLA.md), subject to third-party obligations.

## Workflow

1. Discuss the proposed change with the maintainer in an issue before substantial implementation.
2. Target the canonical branch, feature/mobster-discovery-feed, unless the maintainer explicitly changes it. Use your own local or fork branch for a proposed change; do not create additional upstream release lines.
3. Keep changes focused, explain user impact, and provide relevant reproducible verification. Do not trigger APK distribution or production deployment.
4. Document the origin and license of any reused source, dependency, asset or generated binary.
5. Submit a pull request for owner review. Do not merge or deploy without authorization. Affirmatively assent to the adopted CLA through the maintainer's private process before a contribution is accepted.

## Development configuration

Use your own isolated development database and Firebase project. See docs/MOBSTER_LOCAL_FIREBASE_CONFIG.md for Android configuration. Never request or use production credentials. Keep local environment files, signing keys, generated APKs and logs out of Git. No DRM, authentication, paywall or access-control bypasses. Only lawful, authorized media integrations.

## Security reports

Do not disclose vulnerabilities, private user data, credentials or exploit details in public issues or pull requests. Until a private reporting channel is configured, contact the maintainer privately and request a secure reporting route without including sensitive details.

## Before accepting public contributions

See docs/PUBLIC_RELEASE_SECURITY_GATE.md and docs/PUBLIC_CONTRIBUTION_POLICY_DRAFT.md. The operative terms are in LICENSE and CLA.md. The publication gates remain in force; external contribution intake is closed.
