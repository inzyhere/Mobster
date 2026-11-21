const { onCall, onRequest, HttpsError } = require("firebase-functions/v2/https");
const { createApiHandler } = require("./api");
const { initializeApp } = require("firebase-admin/app");
const { getAuth } = require("firebase-admin/auth");

initializeApp();

const allowedWebOrigins = String(process.env.MOBSTER_ALLOWED_WEB_ORIGINS || "")
  .split(",")
  .map((origin) => origin.trim())
  .filter(Boolean);

exports.mobsterApiV1 = onRequest(
  { cors: false, timeoutSeconds: 15, memory: "256MiB" },
  createApiHandler({
    verifyIdToken: (token, checkRevoked) => getAuth().verifyIdToken(token, checkRevoked),
    allowedOrigins: allowedWebOrigins
  })
);

// Server-side allowlist only. This address is never embedded in the Android APK.
const mobsterAdminEmail = "mr.inzyhere@gmail.com";

exports.claimMobsterAdmin = onCall(
  { enforceAppCheck: false },
  async (request) => {
    if (!request.auth) {
      throw new HttpsError("unauthenticated", "Sign in with Google first.");
    }

    const tokenEmail = String(request.auth.token.email || "").trim().toLowerCase();
    const configuredEmail = String(mobsterAdminEmail || "").trim().toLowerCase();
    const emailVerified = request.auth.token.email_verified === true;

    if (!configuredEmail || !emailVerified || !tokenEmail || tokenEmail !== configuredEmail) {
      throw new HttpsError("permission-denied", "This Google account is not authorized for Mobster administration.");
    }

    const user = await getAuth().getUser(request.auth.uid);
    await getAuth().setCustomUserClaims(user.uid, {
      ...(user.customClaims || {}),
      admin: true
    });

    return { success: true, message: "Administrator access assigned. Refresh your ID token." };
  }
);
