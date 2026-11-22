const { onCall, onRequest, HttpsError } = require("firebase-functions/v2/https");
const { createApiHandler } = require("./api");
const { claimUsername, syncPrivateAccountProfile, setProfilePicture, getCurrentPublicProfile, updatePublicProfile, getPublicProfileByUsername } = require("./identity");
const { followUser, unfollowUser, respondToFollowRequest, listFollowRequests, listFollowingUsers, blockUser, unblockUser, listBlockedUsers, reportUser } = require("./social");
const { getRecommendationModel, setRecommendationModel } = require("./recommendation-sync");
const { deleteMobsterAccount } = require("./account");
const { initializeApp } = require("firebase-admin/app");
const { getAuth } = require("firebase-admin/auth");
const { getFirestore } = require("firebase-admin/firestore");
const { getStorage } = require("firebase-admin/storage");

initializeApp();
const db = getFirestore();
const bucket = getStorage().bucket();

const allowedWebOrigins = String(process.env.MOBSTER_ALLOWED_WEB_ORIGINS || "")
  .split(",")
  .map((origin) => origin.trim())
  .filter(Boolean);

exports.mobsterApiV1 = onRequest(
  { cors: false, timeoutSeconds: 120, memory: "512MiB" },
  createApiHandler({
    verifyIdToken: (token, checkRevoked) => getAuth().verifyIdToken(token, checkRevoked),
    syncPrivateAccountProfile: (args) => syncPrivateAccountProfile({ db, ...args }),
    setProfilePicture: (args) => setProfilePicture({ db, bucket, ...args }),
    claimUsername: ({ uid, requestedUsername }) => claimUsername({
      db,
      uid,
      requestedUsername
    }),
    getCurrentPublicProfile: ({ uid }) => getCurrentPublicProfile({ db, uid }),
    updatePublicProfile: ({ uid, patch }) => updatePublicProfile({ db, uid, patch }),
    getPublicProfileByUsername: ({ requestedUsername, viewerUid }) => getPublicProfileByUsername({ db, requestedUsername, viewerUid }),
    followUser: (args) => followUser({ db, ...args }),
    unfollowUser: (args) => unfollowUser({ db, ...args }),
    respondToFollowRequest: (args) => respondToFollowRequest({ db, ...args }),
    listFollowRequests: (args) => listFollowRequests({ db, ...args }),
    listFollowingUsers: (args) => listFollowingUsers({ db, ...args }),
    blockUser: (args) => blockUser({ db, ...args }),
    unblockUser: (args) => unblockUser({ db, ...args }),
    listBlockedUsers: (args) => listBlockedUsers({ db, ...args }),
    reportUser: (args) => reportUser({ db, ...args }),
    getRecommendationModel: (args) => getRecommendationModel({ db, ...args }),
    setRecommendationModel: (args) => setRecommendationModel({ db, ...args }),
    deleteAccount: ({ uid }) => deleteMobsterAccount({ db, bucket, auth: getAuth(), uid }),
    allowedOrigins: allowedWebOrigins
  })
);

// Server-side UID allowlist. Configure MOBSTER_BOOTSTRAP_ADMIN_UIDS outside source control.
const bootstrapAdminUids = new Set(
  String(process.env.MOBSTER_BOOTSTRAP_ADMIN_UIDS || "")
    .split(",")
    .map((uid) => uid.trim())
    .filter(Boolean)
);

exports.claimMobsterAdmin = onCall(
  { enforceAppCheck: false },
  async (request) => {
    if (!request.auth) {
      throw new HttpsError("unauthenticated", "Sign in with Google first.");
    }

    if (!bootstrapAdminUids.has(request.auth.uid)) {
      throw new HttpsError("permission-denied", "This account is not authorized for Mobster administration.");
    }

    const user = await getAuth().getUser(request.auth.uid);
    await getAuth().setCustomUserClaims(user.uid, {
      ...(user.customClaims || {}),
      admin: true
    });

    return { success: true, message: "Administrator access assigned. Refresh your ID token." };
  }
);
