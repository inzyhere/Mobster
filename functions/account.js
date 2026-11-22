const { FieldValue } = require("firebase-admin/firestore");

const DELETE_BATCH_SIZE = 400;
const DELETE_LEASE_MS = 3 * 60 * 1000;

function accountDeletionError(code, message) {
  const error = new Error(message);
  error.code = code;
  return error;
}

function timestampMillis(value) {
  if (value instanceof Date) return value.getTime();
  if (value && typeof value.toMillis === "function") return value.toMillis();
  return 0;
}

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

  const deletionJobRef = db.collection("accountDeletionJobs").doc(uid);
  const now = Date.now();
  await db.runTransaction(async transaction => {
    const snapshot = await transaction.get(deletionJobRef);
    const previous = snapshot.exists ? snapshot.data() : {};
    if (previous.status === "in_progress" && timestampMillis(previous.leaseUntil) > now) {
      throw accountDeletionError(
        "account_deletion_in_progress",
        "Account deletion is already running. Retry after a short wait."
      );
    }
    transaction.set(deletionJobRef, {
      status: "in_progress",
      attempt: Number.isSafeInteger(previous.attempt) ? previous.attempt + 1 : 1,
      startedAt: FieldValue.serverTimestamp(),
      updatedAt: FieldValue.serverTimestamp(),
      leaseUntil: new Date(now + DELETE_LEASE_MS)
    }, { merge: true });
  });

  try {
    await auth.updateUser(uid, { disabled: true });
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
    // The Auth deletion is final. A stale job marker is harmless and can be
    // cleaned later; never turn a successful deletion into a reported failure.
    await deletionJobRef.delete().catch(cleanupError => {
      console.error("Mobster account deletion completed but its job marker remains.", {
        cleanupCode: cleanupError && cleanupError.code
      });
    });
    return { deleted: true };
  } catch (error) {
    // Restore sign-in if a transient cleanup failure left the account partially
    // intact. A subsequent retry safely repeats the idempotent deletion steps.
    try {
      await auth.updateUser(uid, { disabled: false });
    } catch (recoveryError) {
      await deletionJobRef.set({
        status: "retryable",
        recoveryFailed: true,
        leaseUntil: new Date(0),
        updatedAt: FieldValue.serverTimestamp()
      }, { merge: true }).catch(() => {});
      console.error("Mobster account cleanup failed and sign-in recovery also failed.", {
        cleanupCode: error && error.code,
        recoveryCode: recoveryError && recoveryError.code
      });
      const fatal = new Error("Account cleanup failed and sign-in could not be restored. Contact Mobster support.");
      fatal.code = "account_recovery_failed";
      fatal.cause = error;
      throw fatal;
    }
    await deletionJobRef.set({
      status: "retryable",
      recoveryFailed: false,
      leaseUntil: new Date(0),
      updatedAt: FieldValue.serverTimestamp()
    }, { merge: true }).catch(async markerError => {
      // If Firestore is unavailable after sign-in was restored, try removing
      // the lock so the owner is not left unable to use their account.
      await deletionJobRef.delete().catch(deleteError => {
        console.error("Mobster account cleanup recovery could not update or clear its job marker.", {
          markerCode: markerError && markerError.code,
          deleteCode: deleteError && deleteError.code
        });
      });
    });
    throw error;
  }
}

module.exports = { deleteMobsterAccount };
