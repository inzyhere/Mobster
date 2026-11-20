const { onCall, HttpsError } = require("firebase-functions/v2/https");
const { defineString } = require("firebase-functions/params");
const { initializeApp } = require("firebase-admin/app");
const { getAuth } = require("firebase-admin/auth");

initializeApp();

// Configure this value during deployment. Never put an admin email in the APK
// or allow a client to submit an arbitrary email/role.
const mobsterAdminEmail = defineString("MOBSTER_ADMIN_EMAIL");

exports.claimMobsterAdmin = onCall(
  { enforceAppCheck: false },
  async (request) => {
    if (!request.auth) {
      throw new HttpsError("unauthenticated", "Sign in with Google first.");
    }

    const tokenEmail = String(request.auth.token.email || "").trim().toLowerCase();
    const configuredEmail = String(mobsterAdminEmail.value() || "").trim().toLowerCase();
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
