# Mobster Firebase Functions

This folder contains the callable administrator-claim bootstrap.

Deployment must be performed by a trusted project maintainer:

1. Install Firebase CLI and authenticate with the Mobster Firebase project.
2. From the repository root, run `firebase functions:config:set` is **not** used; the function uses the deploy-time parameter `MOBSTER_ADMIN_EMAIL`.
3. Deploy with `firebase deploy --only functions:claimMobsterAdmin` and provide the exact verified Google email when Firebase prompts for the parameter.
4. The configured email is checked server-side against the authenticated, verified Firebase ID token. Other users receive permission denied.

Do not put service-account keys, admin passwords, or private credentials in this repository or APK. The function must be deployed before the in-app administrator verification button can succeed.
