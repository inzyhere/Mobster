const { FieldValue } = require("firebase-admin/firestore");

const USERNAME_PATTERN = /^[a-z0-9][a-z0-9_]{1,18}[a-z0-9]$/;
const RESERVED_USERNAMES = new Set([
  "admin", "administrator", "api", "help", "mobster", "moderator",
  "null", "official", "root", "security", "staff", "support", "undefined"
]);
const USERNAME_CHANGE_COOLDOWN_MS = 30 * 24 * 60 * 60 * 1000;

class IdentityError extends Error {
  constructor(code, message) {
    super(message);
    this.name = "IdentityError";
    this.code = code;
  }
}

function normalizeUsername(value) {
  if (typeof value !== "string") {
    throw new IdentityError("invalid_username", "Choose a username containing 3 to 20 letters, numbers, or underscores.");
  }
  const username = value.trim().replace(/^@/, "").toLowerCase();
  if (!USERNAME_PATTERN.test(username)) {
    throw new IdentityError("invalid_username", "Username must be 3–20 characters, use letters, numbers, or underscores, and start and end with a letter or number.");
  }
  if (RESERVED_USERNAMES.has(username)) {
    throw new IdentityError("reserved_username", "That username is reserved.");
  }
  return username;
}

function timestampMillis(value) {
  if (!value) return null;
  if (typeof value.toMillis === "function") return value.toMillis();
  if (value instanceof Date) return value.getTime();
  return null;
}

async function claimUsername({ db, uid, requestedUsername, now = Date.now }) {
  const username = normalizeUsername(requestedUsername);
  if (!uid) throw new IdentityError("unauthenticated", "Sign in is required.");

  const userRef = db.collection("users").doc(uid);
  const publicProfileRef = db.collection("publicProfiles").doc(uid);
  const reservationRef = db.collection("usernameReservations").doc(username);

  return db.runTransaction(async (transaction) => {
    const [userSnapshot, profileSnapshot, reservationSnapshot] = await Promise.all([
      transaction.get(userRef),
      transaction.get(publicProfileRef),
      transaction.get(reservationRef)
    ]);

    if (!userSnapshot.exists) {
      throw new IdentityError("profile_not_found", "Complete account setup before choosing a username.");
    }

    const privateProfile = userSnapshot.data() || {};
    const previousProfile = profileSnapshot.exists ? profileSnapshot.data() : {};
    const previousUsername = typeof previousProfile.username === "string"
      ? previousProfile.username
      : null;

    if (reservationSnapshot.exists && reservationSnapshot.data().uid !== uid) {
      throw new IdentityError("username_taken", "That username is already taken.");
    }

    const isChanging = Boolean(previousUsername && previousUsername !== username);
    if (isChanging) {
      const lastChange = timestampMillis(previousProfile.lastUsernameChangeAt);
      if (lastChange !== null && now() - lastChange < USERNAME_CHANGE_COOLDOWN_MS) {
        throw new IdentityError("username_change_cooldown", "You can change your username once every 30 days.");
      }
    }

    let previousReservationSnapshot = null;
    let previousReservationRef = null;
    if (isChanging) {
      previousReservationRef = db.collection("usernameReservations").doc(previousUsername);
      previousReservationSnapshot = await transaction.get(previousReservationRef);
    }

    const serverNow = FieldValue.serverTimestamp();
    // Never copy private account fields into the public profile implicitly.
    // A future profile-edit API must require an explicit user choice.
    const displayName = typeof previousProfile.displayName === "string"
      ? previousProfile.displayName.slice(0, 40)
      : "";

    if (!reservationSnapshot.exists) {
      transaction.create(reservationRef, { uid, createdAt: serverNow });
    }
    if (isChanging && previousReservationSnapshot && previousReservationSnapshot.exists &&
        previousReservationSnapshot.data().uid === uid) {
      transaction.delete(previousReservationRef);
    }

    const publicProfile = {
      username,
      usernameNormalized: username,
      displayName,
      bio: typeof previousProfile.bio === "string" ? previousProfile.bio.slice(0, 160) : "",
      avatarUrl: typeof previousProfile.avatarUrl === "string" ? previousProfile.avatarUrl : "",
      visibility: previousProfile.visibility === "public" ? "public" : "private",
      discoverable: previousProfile.visibility === "public" && previousProfile.discoverable === true,
      createdAt: previousProfile.createdAt || serverNow,
      updatedAt: serverNow
    };
    if (isChanging) publicProfile.lastUsernameChangeAt = serverNow;
    else if (previousProfile.lastUsernameChangeAt) {
      publicProfile.lastUsernameChangeAt = previousProfile.lastUsernameChangeAt;
    }

    transaction.set(publicProfileRef, publicProfile);
    return {
      username,
      visibility: publicProfile.visibility,
      discoverable: publicProfile.discoverable
    };
  });
}

module.exports = {
  IdentityError,
  normalizeUsername,
  claimUsername,
  USERNAME_CHANGE_COOLDOWN_MS
};
