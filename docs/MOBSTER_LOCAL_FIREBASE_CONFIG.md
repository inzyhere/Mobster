# Local Firebase Android client configuration

The Google Services Gradle plugin requires app/google-services.json. This file is local and ignored by Git. The tracked template retains public Firebase project metadata but contains no API key.

For the owner's existing Firebase project, place MOBSTER_FIREBASE_API_KEY in the root .env file (one NAME=value line, file mode 0600) or export it in the local shell. Run python scripts/prepare-firebase-config.py before direct Gradle/OpenCode builds. The Termux build helper calls it automatically. Do not source an untrusted .env file. The generator does not print the key.

Contributors should use a separate Firebase development project, register the Android package com.inzyhere.universalvideoextractor, download its google-services.json to app/, and leave MOBSTER_FIREBASE_API_KEY unset. The generator accepts that local file and refuses to overwrite a different project with the owner template. Never grant contributors production credentials.

Existing checkouts must preserve their current client key locally before pulling the commit that untracks the JSON. If lost, download a fresh configuration from the Firebase console. Existing Git history is unchanged. CI Android jobs now require local configuration provisioning; no workflows are enabled or run by this change.

Firebase client API keys are not server secrets and can still be extracted from compiled apps. Restrict key usage, verify deployed Firebase rules, authorization, and App Check where supported. Do not place Firebase Admin credentials, DATABASE_URL, Tavily keys or signing secrets in the Android configuration.

Reference: https://firebase.google.com/docs/projects/api-keys
