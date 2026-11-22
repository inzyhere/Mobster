# Mobster Firebase Functions

This directory contains the Mobster Firebase Functions v2 backend.

## API

`index.js` exports the versioned `mobsterApiV1` HTTP function. The handler in `api.js` verifies Firebase ID tokens for authenticated routes and delegates identity, profile, social, and consent-gated recommendation operations to focused modules.

Implemented route groups are documented in [the OpenAPI v1 contract](../docs/openapi-v1.yaml). The API includes health and principal verification, private account-profile synchronization, username reservation, public-profile reads/updates, validated profile-picture attachment/removal, social relationship operations, moderation reports, and opt-in recommendation-model synchronization.

Profile pictures are uploaded to the owner's `profilePictures/{uid}/` Storage path. Storage rules restrict writes to the owner, allow only JPEG/PNG/WebP up to 5 MB, and allow reads to the owner or discoverable profiles. The API verifies the uploaded object's path and metadata before attaching it to the public profile. The Firebase Storage bucket must be initialized in the project before this flow can be used.

## Authentication and identity

Android sign-in uses Google Credential Manager and Firebase Authentication. Mobster API requests send a Firebase ID token as a Bearer token. The server verifies the token and derives the UID from verified claims; clients must never submit a UID or role as authority.

Google sign-in for Mobster is separate from optional YouTube authorization. YouTube access tokens and provider cookies must never be sent to Mobster identity endpoints or stored in the private account profile.

## Administrator bootstrap

The callable `claimMobsterAdmin` grants the administrator custom claim only when the signed-in UID appears in the server-side `MOBSTER_BOOTSTRAP_ADMIN_UIDS` environment allowlist. The Android client cannot choose or assign an admin role.

Configure the allowlist through trusted deployment configuration, never source control. Do not use an email address or client-provided profile field as the authorization source.

## Local verification

From this directory, with Node.js 22 installed:

```bash
npm ci
npm test
npm run lint
```

## Deployment

A trusted project maintainer must authenticate with Firebase and select the existing project before deployment. Deployment may require Cloud Functions billing configuration. A GitHub commit does not deploy backend code. Do not enable billing or deploy paid resources without explicit approval.

Never commit service-account keys, admin credentials, OAuth access tokens, or private provider cookies.
