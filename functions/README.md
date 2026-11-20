# Mobster Firebase Functions

This folder contains the callable administrator-claim bootstrap.

The server-side allowlist is currently configured to **mr.inzyhere@gmail.com** in `functions/index.js`. The function grants `admin: true` only to a signed-in Firebase user whose Google email is verified and exactly matches that address. The Android client cannot choose or assign an admin role.

A trusted project maintainer must deploy the function to Firebase:

```bash
firebase login
firebase use mobster-cac5b
firebase deploy --only functions:claimMobsterAdmin
```

The deployment requires the Firebase project to have Cloud Functions enabled and any required billing/plan setup completed. A GitHub commit does not deploy backend code to Firebase.

Never put service-account keys, admin passwords, or private credentials in this repository or APK. After deployment, sign in to Mobster with the approved account and tap **Verify administrator access** in Me.
