const test = require("node:test");
const assert = require("node:assert/strict");
const { normalizeUsername, IdentityError, claimUsername, USERNAME_CHANGE_COOLDOWN_MS } = require("./identity");

function fakeDb(initial = {}) {
  const documents = new Map(Object.entries(initial));
  const ref = (collection, id) => ({ path: collection + "/" + id });
  const db = {
    documents,
    collection(name) {
      return { doc(id) { return ref(name, id); } };
    },
    async runTransaction(callback) {
      const writes = [];
      const transaction = {
        async get(documentRef) {
          const value = documents.get(documentRef.path);
          return { exists: value !== undefined, data: () => value };
        },
        create(documentRef, value) { writes.push({ type: "create", path: documentRef.path, value }); },
        set(documentRef, value) { writes.push({ type: "set", path: documentRef.path, value }); },
        delete(documentRef) { writes.push({ type: "delete", path: documentRef.path }); }
      };
      const result = await callback(transaction);
      for (const write of writes) {
        if (write.type === "delete") documents.delete(write.path);
        else if (write.type === "create" && documents.has(write.path)) {
          throw new Error("already exists");
        } else documents.set(write.path, write.value);
      }
      return result;
    }
  };
  return db;
}

test("username normalization is case-insensitive and accepts an optional @ prefix", () => {
  assert.equal(normalizeUsername("@Inzy_2026"), "inzy_2026");
});

test("username validation rejects short, malformed, and reserved names", () => {
  for (const value of ["ab", "a-b", "_alice", "alice_", "admin", "support", ""]) {
    assert.throws(() => normalizeUsername(value), IdentityError);
  }
});

test("username validation rejects non-string input", () => {
  assert.throws(() => normalizeUsername(123), (error) => error.code === "invalid_username");
});

test("first username claim creates a private profile and a server-owned reservation", async () => {
  const db = fakeDb({
    "users/user-1": {
      uid: "user-1",
      displayName: "Alice",
      email: "private@example.invalid",
      photoUrl: "https://private.example/avatar"
    }
  });
  const result = await claimUsername({ db, uid: "user-1", requestedUsername: "Alice_1" });
  const profile = db.documents.get("publicProfiles/user-1");
  assert.deepEqual(result, { username: "alice_1", visibility: "private", discoverable: false });
  assert.equal(db.documents.get("usernameReservations/alice_1").uid, "user-1");
  assert.equal(profile.displayName, "");
  assert.equal(profile.visibility, "private");
  assert.equal(profile.discoverable, false);
  assert.equal(profile.email, undefined);
  assert.equal(profile.photoUrl, undefined);
});

test("a username reserved by another account cannot be claimed", async () => {
  const db = fakeDb({
    "users/user-1": { uid: "user-1", displayName: "Alice" },
    "usernameReservations/alice_1": { uid: "user-2" }
  });
  await assert.rejects(
    claimUsername({ db, uid: "user-1", requestedUsername: "alice_1" }),
    (error) => error.code === "username_taken"
  );
  assert.equal(db.documents.has("publicProfiles/user-1"), false);
});

test("username changes release the previous reservation after the cooldown", async () => {
  const now = Date.now();
  const db = fakeDb({
    "users/user-1": { uid: "user-1", displayName: "Alice" },
    "publicProfiles/user-1": {
      username: "alice_old",
      displayName: "Alice",
      visibility: "private",
      discoverable: false,
      lastUsernameChangeAt: { toMillis: () => now - USERNAME_CHANGE_COOLDOWN_MS - 1000 }
    },
    "usernameReservations/alice_old": { uid: "user-1" }
  });
  const result = await claimUsername({ db, uid: "user-1", requestedUsername: "alice_new", now: () => now });
  assert.equal(result.username, "alice_new");
  assert.equal(db.documents.has("usernameReservations/alice_old"), false);
  assert.equal(db.documents.get("usernameReservations/alice_new").uid, "user-1");
});

test("username changes are rate-limited for 30 days", async () => {
  const now = Date.now();
  const db = fakeDb({
    "users/user-1": { uid: "user-1", displayName: "Alice" },
    "publicProfiles/user-1": {
      username: "alice_old",
      lastUsernameChangeAt: { toMillis: () => now - 1000 }
    },
    "usernameReservations/alice_old": { uid: "user-1" }
  });
  await assert.rejects(
    claimUsername({ db, uid: "user-1", requestedUsername: "alice_new", now: () => now }),
    (error) => error.code === "username_change_cooldown"
  );
});
test("initial username claim starts the 30-day change cooldown", async () => {
  const now = Date.now();
  const db = fakeDb({
    "users/user-1": { uid: "user-1", displayName: "Alice" }
  });
  await claimUsername({ db, uid: "user-1", requestedUsername: "alice_old", now: () => now });
  const claimedProfile = db.documents.get("publicProfiles/user-1");
  assert.ok(claimedProfile.lastUsernameChangeAt);
  // Simulate Firestore returning the committed server timestamp on the next read.
  claimedProfile.lastUsernameChangeAt = { toMillis: () => now };
  await assert.rejects(
    claimUsername({ db, uid: "user-1", requestedUsername: "alice_new", now: () => now + 1000 }),
    (error) => error.code === "username_change_cooldown"
  );
});
