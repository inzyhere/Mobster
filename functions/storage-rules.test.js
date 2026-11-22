const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const rules = fs.readFileSync(path.join(__dirname, "..", "storage.rules"), "utf8");

test("profile picture storage is scoped to the authenticated owner's UID path", () => {
  assert.match(rules, /match \/profilePictures\/\{uid\}\/\{fileName\}/);
  assert.match(rules, /request\.auth\.uid == uid/);
  assert.match(rules, /allow create, update: if !accountDeletionInProgress\(uid\) && signedInAs\(uid\)/);
  assert.match(rules, /allow delete: if !accountDeletionInProgress\(uid\) && signedInAs\(uid\)/);
});

test("profile picture storage enforces size and raster MIME restrictions", () => {
  assert.match(rules, /request\.resource\.size > 0/);
  assert.match(rules, /request\.resource\.size <= 5 \* 1024 \* 1024/);
  assert.match(rules, /image\/\(jpeg\|png\|webp\)/);
});

test("profile pictures are readable by others only for discoverable accounts", () => {
  assert.match(rules, /profileIsDiscoverable\(uid\)/);
  assert.match(rules, /signedInAs\(uid\) \|\| profileIsDiscoverable\(uid\)/);
});


test("profile-picture access is blocked while account deletion is in progress", () => {
  assert.match(rules, /function accountDeletionInProgress\(uid\)/);
  assert.match(rules, /allow read: if !accountDeletionInProgress\(uid\)/);
  assert.match(rules, /allow create, update: if !accountDeletionInProgress\(uid\)/);
  assert.match(rules, /allow delete: if !accountDeletionInProgress\(uid\)/);
});

test("profile storage remains locked when sign-in recovery fails", () => {
  assert.match(rules, /data\.recoveryFailed == true/);
  assert.match(rules, /data\.status != 'retryable'/);
});
