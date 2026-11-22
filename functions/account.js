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
 * This operation is idempotent so a caller can retry after a transient failure.
 * Moderation reports are retained but account identifiers are removed, preserving
 * the report record without retaining the deleted account's identity.
 */
async function deleteMobsterAccount({ db, bucket, auth, uid }) {
  if (!uid || typeof uid !== "string") {
    const error = new Error("A valid account is required.");
    error.code = "unauthenticated";
    throw error;
  }
  if (!db || !auth || typeof auth.deleteUser !== "function") {
    throw new Error("Account deletion is temporarily unavailable.");
  }

  // Remove relationships in both directions so no orphaned follow/request/block
  // edges continue to reference the deleted UID.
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

  // Remove every reservation owned by this UID, including stale legacy claims.
  await deleteMatchingDocuments(db, "usernameReservations", "uid", uid);

  if (!bucket || typeof bucket.deleteFiles !== "function") {
    throw new Error("Profile-picture cleanup is unavailable; account deletion was not finalized.");
  }
  await bucket.deleteFiles({ prefix: `profilePictures/${uid}/`, force: true });

  const publicProfileRef = db.collection("publicProfiles").doc(uid);
  await publicProfileRef.delete();

  const recommendationRef = db.collection("recommendationModels").doc(uid);
  await recommendationRef.delete();

  // The root account may contain savedVideos, history, private and future
  // subcollections. Recursive deletion prevents orphaned private descendants.
  const privateAccountRef = db.collection("users").doc(uid);
  if (typeof db.recursiveDelete === "function") {
    await db.recursiveDelete(privateAccountRef);
  } else {
    throw new Error("Recursive account cleanup is unavailable; account deletion was not finalized.");
  }

  // Delete the Firebase identity last. If any data cleanup fails, the account
  // remains sign-in capable so the same endpoint can safely retry the cleanup.
  await auth.deleteUser(uid);
  return { deleted: true };
}

module.exports = { deleteMobsterAccount };
