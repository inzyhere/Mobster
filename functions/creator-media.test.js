"use strict";

const test = require("node:test");
const assert = require("node:assert/strict");
const {
  validateCreatorMediaInput,
  isCreatorMediaPublishable,
  publicationStateFor,
  MAX_VIDEO_BYTES
} = require("./creator-media");

const valid = {
  title: "A Mobster creator video",
  description: "A short description",
  fileName: "clip.mp4",
  contentType: "video/mp4",
  sizeBytes: 1024,
  rightsBasis: "owns",
  rightsAccepted: true
};

test("creator media accepts bounded video metadata and explicit rights attestation", () => {
  const result = validateCreatorMediaInput(valid);
  assert.equal(result.title, valid.title);
  assert.equal(result.rightsBasis, "owns");
});

test("creator media rejects undeclared fields, unsupported MIME and oversized uploads", () => {
  assert.throws(() => validateCreatorMediaInput({ ...valid, ownerUid: "forged" }), { code: "invalid_media" });
  assert.throws(() => validateCreatorMediaInput({ ...valid, contentType: "image/png" }), { code: "unsupported_media_type" });
  assert.throws(() => validateCreatorMediaInput({ ...valid, sizeBytes: MAX_VIDEO_BYTES + 1 }), { code: "invalid_size" });
  assert.throws(() => validateCreatorMediaInput({ ...valid, rightsAccepted: false }), { code: "rights_attestation_required" });
});

test("creator media cannot publish until upload, processing, rights, safety and moderation all pass", () => {
  const base = {
    visibility: "public", deletedAt: null, uploadState: "uploaded",
    processingState: "ready", rightsState: "cleared",
    safetyState: "clean", moderationState: "approved"
  };
  assert.equal(isCreatorMediaPublishable(base), true);
  assert.equal(publicationStateFor(base), "published");
  for (const gate of ["uploadState", "processingState", "rightsState", "safetyState", "moderationState"]) {
    const blocked = { ...base, [gate]: "pending" };
    assert.equal(isCreatorMediaPublishable(blocked), false, gate);
    assert.equal(publicationStateFor(blocked), "pending", gate);
  }
  assert.equal(isCreatorMediaPublishable({ ...base, visibility: "private" }), false);
  assert.equal(isCreatorMediaPublishable({ ...base, deletedAt: "deleted" }), false);
});
