const { FieldValue } = require("firebase-admin/firestore");

const DELETE_BATCH_SIZE = 400;

async function deleteMatchingDocuments(db, collectionName, field, uid, transform) {
  while (true) {
    const snapshot = await db.collection(collectionName)
      .where(field, "==", uid)
      .limit(DELETE_BATCH_SIZE)
      .get();
    if (snapshot.empty) return;
    const batch = db.batch();
    for (const document of snapshot.docs) {
      if (transform) batch.update(document.ref, transform());
      else batch.delete(document.ref);
    }
    await batch.commit();
    if (snapshot.size < DELETE_BATCH_SIZE) return;
  }
}

/**
 * Delete one authenticated user's Mobster-owned account data.
 *
 * The Auth account is temporarily disabled during cleanup so new authenticated
 * API requests cannot recreate private data while deletion is in progress.
 * If cleanup fails, the account is re-enabled so the user can retry. The
 * operation is idempotent; moderation reports remain with account IDs removed.
 */
async function deleteMobsterAccount({ db, bucket, auth, uid }) {
  if (!uid || typeof uid !== "string") {
    const error = new Error("A valid account is required.");
    error.code = "unauthenticated";
    throw error;
  }
  if (!db || !auth || typeof auth.deleteUser !== "function" ||
      typeof auth.updateUser !== "function") {
    throw new Error("Account deletion is temporarily unavailable.");
  }
  if (!bucket || typeof bucket.deleteFiles !== "function") {
    throw new Error("Profile-picture cleanup is unavailable; account deletion was not finalized.");
  }
  if (typeof db.recursiveDelete !== "function") {
    throw new Error("Recursive account cleanup is unavailable; account deletion was not finalized.");
  }

  await auth.updateUser(uid, { disabled: true });
  try {
    // Remove relationships in both directions so no orphaned social edges
    // continue to reference the deleted UID.
    await Promise.all([
      deleteMatchingDocuments(db, "followEdges", "followerUid", uid),
      deleteMatchingDocuments(db, "followEdges", "followedUid", uid),
      deleteMatchingDocuments(db, "followRequests", "requesterUid", uid),
      deleteMatchingDocuments(db, "followRequests", "targetUid", uid),
      deleteMatchingDocuments(db, "blockEdges", "blockerUid", uid),
      deleteMatchingDocuments(db, "blockEdges", "blockedUid", uid)
    ]);

    // Preserve moderation evidence while removing personal account identifiers.
    await deleteMatchingDocuments(db, "userReports", "reporterUid", uid, () => ({
      reporterUid: FieldValue.delete(),
      reporterAccountDeleted: true
    }));
    await deleteMatchingDocuments(db, "userReports", "reportedUid", uid, () => ({
      reportedUid: FieldValue.delete(),
      reportedAccountDeleted: true
    }));

    // Remove any staff membership and anonymize retained staff audit references.
    await db.collection("staffMemberships").doc(uid).delete();
    await deleteMatchingDocuments(db, "staffMembershipAudit", "actorUid", uid, () => ({
      actorUid: FieldValue.delete(),
      actorAccountDeleted: true
    }));
    await deleteMatchingDocuments(db, "staffMembershipAudit", "targetUid", uid, () => ({
      targetUid: FieldValue.delete(),
      targetAccountDeleted: true
    }));

    // Remove every reservation owned by this UID, including stale legacy claims.
    await deleteMatchingDocuments(db, "usernameReservations", "uid", uid);

    await bucket.deleteFiles({ prefix: `profilePictures/${uid}/`, force: true });

    await db.collection("publicProfiles").doc(uid).delete();
    await db.collection("recommendationModels").doc(uid).delete();

    // The root account may contain savedVideos, history, private and future
    // subcollections. Recursive deletion prevents orphaned private descendants.
    await db.recursiveDelete(db.collection("users").doc(uid));

    // Delete the Firebase identity last, after all Mobster-owned data is removed.
    await auth.deleteUser(uid);
    return { deleted: true };
  } catch (error) {
    // Restore sign-in if a transient cleanup failure left the account partially
    // intact. A subsequent retry safely repeats the idempotent deletion steps.
    try {
      await auth.updateUser(uid, { disabled: false });
    } catch (recoveryError) {
      console.error("Mobster account cleanup failed and sign-in recovery also failed.", {
        cleanupCode: error && error.code,
        recoveryCode: recoveryError && recoveryError.code
      });
      const fatal = new Error("Account cleanup failed and sign-in could not be restored. Contact Mobster support.");
      fatal.code = "account_recovery_failed";
      fatal.cause = error;
      throw fatal;
    }
    throw error;
  }
}

module.exports = { deleteMobsterAccount };
