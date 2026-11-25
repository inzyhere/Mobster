const test = require("node:test");
const assert = require("node:assert/strict");
const {
  VerifiedEmailAuthError,
  createVerifiedEmailAuthService,
  normalizeEmail,
  normalizeUsername
} = require("./verified-email-auth");

function createMemoryDb() {
  const rows = new Map();
  function ref(path) {
    return {
      path,
      async get() {
        const value = rows.get(path);
        return { exists: value !== undefined, data: () => value && structuredClone(value) };
      },
      async set(value, options = {}) {
        rows.set(path, options.merge ? { ...(rows.get(path) || {}), ...structuredClone(value) } : structuredClone(value));
      },
      async delete() { rows.delete(path); },
      collection(name) { return collection(path + "/" + name); }
    };
  }
  function collection(path) {
    return { doc: id => ref(path + "/" + id) };
  }
  return {
    collection,
    async runTransaction(callback) {
      const writes = [];
      const tx = {
        async get(documentRef) { return documentRef.get(); },
        set(documentRef, value, options) { writes.push(() => documentRef.set(value, options)); },
        delete(documentRef) { writes.push(() => documentRef.delete()); }
      };
      const result = await callback(tx);
      for (const write of writes) await write();
      return result;
    },
    async seed(path, value) { rows.set(path, structuredClone(value)); },
    async read(path) { const value = rows.get(path); return value && structuredClone(value); }
  };
}

test("username and contact email normalization enforce bounded canonical values", () => {
  assert.equal(normalizeUsername("@Creator_01"), "creator_01");
  assert.equal(normalizeEmail("  OWNER@Example.COM "), "owner@example.com");
  assert.throws(() => normalizeUsername("ab"), VerifiedEmailAuthError);
  assert.throws(() => normalizeEmail("not-an-email"), VerifiedEmailAuthError);
});

test("verified email binding rejects unverified claims and enforces unique ownership", async () => {
  const db = createMemoryDb();
  const service = createVerifiedEmailAuthService({ db, auth: {} });
  await assert.rejects(
    service.bindVerifiedContactEmail({ uid: "u1", email: "owner@example.com", emailVerified: false }),
    error => error.code === "email_not_verified"
  );
  await service.bindVerifiedContactEmail({ uid: "u1", email: "owner@example.com", emailVerified: true });
  await assert.rejects(
    service.bindVerifiedContactEmail({ uid: "u2", email: "owner@example.com", emailVerified: true }),
    error => error.code === "email_in_use"
  );
  const stored = await service.getContactEmail({ uid: "u1" });
  assert.equal(stored.email, "owner@example.com");
  assert.equal(stored.verified, true);
});

test("username password enrollment uses the UID reservation and exchanges only valid credentials", async () => {
  const db = createMemoryDb();
  const auth = {
    getUser: async uid => ({ uid, email: "owner@example.com", emailVerified: true, disabled: false, multiFactor: { enrolledFactors: [] } })
  };
  const service = createVerifiedEmailAuthService({ db, auth });
  const emailKey = "verified-email-key";
  await db.seed("usernameReservations/creator_01", { uid: "u1" });
  await db.seed("users/u1/private/contact", { email: "owner@example.com", emailKey, verifiedAt: new Date() });
  await service.enrollUsernamePassword({ uid: "u1", username: "creator_01", password: "a-long-unique-password", verifiedEmail: "owner@example.com" });
  const result = await service.exchangeUsernamePassword({
    username: "creator_01", password: "a-long-unique-password", clientAddress: "127.0.0.1"
  });
  assert.equal(result.email, "owner@example.com");
  await assert.rejects(
    service.exchangeUsernamePassword({ username: "creator_01", password: "wrong-password", clientAddress: "127.0.0.1" }),
    error => error.code === "invalid_credentials"
  );
});

test("username password exchange returns verified email after password proof for MFA-enrolled accounts", async () => {
  const db = createMemoryDb();
  const auth = {
    getUser: async uid => ({ uid, disabled: false, multiFactor: { enrolledFactors: [{ uid: "factor-1" }] } }),
    createCustomToken: async () => { throw new Error("Must not mint a token for an MFA account."); }
  };
  const service = createVerifiedEmailAuthService({ db, auth });
  await db.seed("usernameReservations/creator_02", { uid: "u2" });
  await db.seed("users/u2/private/contact", { email: "owner2@example.com", emailKey: "key-2", verifiedAt: new Date() });
  await service.enrollUsernamePassword({ uid: "u2", username: "creator_02", password: "another-long-password", verifiedEmail: "owner2@example.com" });
  const result = await service.exchangeUsernamePassword({
    username: "creator_02", password: "another-long-password", clientAddress: "127.0.0.2"
  });
  assert.equal(result.email, "owner2@example.com");
});


test("username changes move the private login index without changing the UID", async () => {
  const db = createMemoryDb();
  const service = createVerifiedEmailAuthService({
    db,
    auth: { getUser: async uid => ({ uid, disabled: false, multiFactor: { enrolledFactors: [] } }), createCustomToken: async uid => "token-for-" + uid }
  });
  await db.seed("usernameReservations/creator_old", { uid: "u3" });
  await db.seed("users/u3/private/contact", { email: "owner3@example.com", emailKey: "key-3", verifiedAt: new Date() });
  await service.enrollUsernamePassword({ uid: "u3", username: "creator_old", password: "another-unique-password", verifiedEmail: "owner3@example.com" });
  await db.seed("usernameReservations/creator_new", { uid: "u3" });
  await db.collection("usernameReservations").doc("creator_old").delete();
  await service.syncUsernameCredentialUsername({ uid: "u3", username: "creator_new" });
  assert.equal(await db.read("usernameLoginIndex/creator_old"), undefined);
  assert.equal((await db.read("usernameLoginIndex/creator_new")).uid, "u3");
  assert.equal((await db.read("usernameLoginCredentials/u3")).username, "creator_new");
});
