const test = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");

const rules = fs.readFileSync(path.join(__dirname, "..", "storage.rules"), "utf8");

test("profile picture storage is scoped to the authenticated owner's UID path", () => {
  assert.match(rules, /match \/profilePictures\/\{uid\}\/\{fileName\}/);
  assert.match(rules, /request\.auth\.uid == uid/);
  assert.match(rules, /allow create, update: if signedInAs\(uid\)/);
  assert.match(rules, /allow delete: if signedInAs\(uid\)/);
});

test("profile picture storage enforces size and raster MIME restrictions", () => {
  assert.match(rules, /request\.resource\.size > 0/);
  assert.match(rules, /request\.resource\.size <= 5 \* 1024 \* 1024/);
  assert.match(rules, /image\/\(jpeg\|png\|webp\)/);
});

test("profile pictures are public only when profile visibility and discoverability are both enabled", () => {
  assert.match(rules, /profile\.visibility == 'public'/);
  assert.match(rules, /profile\.discoverable == true/);
  assert.match(rules, /signedInAs\(uid\) \|\| profileIsPublicAndDiscoverable\(uid\)/);
});
