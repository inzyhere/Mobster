const test = require("node:test");
const assert = require("node:assert/strict");
const { normalizeUsername, IdentityError } = require("./identity");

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
