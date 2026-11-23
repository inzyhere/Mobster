const test = require("node:test");
const assert = require("node:assert/strict");
const { createPost, listPosts, deletePost, MAX_AUDIO_BYTES } = require("./posts");

test("post creation rejects unsupported image and video post types", async () => {
  for (const type of ["image", "video", "photo", "clip"]) {
    await assert.rejects(
      createPost({ db: null, bucket: null, uid: "user", type, postId: "post_identifier_001" }),
      error => error.code === "invalid_post_type"
    );
  }
});

test("text posts reject empty, oversized and media-attached payloads", async () => {
  await assert.rejects(
    createPost({ db: null, uid: "user", type: "text", text: "   ", postId: "post_identifier_001" }),
    error => error.code === "invalid_post_text"
  );
  await assert.rejects(
    createPost({ db: null, uid: "user", type: "text", text: "x".repeat(2001), postId: "post_identifier_001" }),
    error => error.code === "invalid_post_text"
  );
  await assert.rejects(
    createPost({ db: null, uid: "user", type: "text", text: "hello", postId: "post_identifier_001", mediaPath: "image.png" }),
    error => error.code === "invalid_post_media"
  );
});

test("audio posts require the exact owner and post-scoped Storage object path", async () => {
  await assert.rejects(
    createPost({
      db: null, bucket: null, uid: "user", type: "audio",
      postId: "post_identifier_001", mediaPath: "userPosts/other/post_identifier_001/media"
    }),
    error => error.code === "invalid_post_media"
  );
  assert.equal(MAX_AUDIO_BYTES, 25 * 1024 * 1024);
});

test("post listing and deletion require a verified actor and valid post identity", async () => {
  await assert.rejects(listPosts({ db: null, uid: "", requestedUsername: "creator_1" }),
    error => error.code === "unauthenticated");
  await assert.rejects(deletePost({ db: null, uid: "user", postId: "short" }),
    error => error.code === "invalid_post_id");
});


test("post reporting rejects invalid reasons and oversized details before database writes", async () => {
  const { reportPost } = require("./posts");
  await assert.rejects(
    reportPost({ db: null, uid: "reporter", postId: "post_identifier_001", reason: "invalid" }),
    error => error.code === "invalid_report_reason"
  );
  await assert.rejects(
    reportPost({ db: null, uid: "reporter", postId: "post_identifier_001", reason: "spam", details: "x".repeat(501) }),
    error => error.code === "invalid_report_details"
  );
  await assert.rejects(
    reportPost({ db: null, uid: "reporter", postId: "bad", reason: "spam" }),
    error => error.code === "post_not_found"
  );
});


test("post audio URL lookup rejects unauthenticated or malformed identities", async () => {
  const { getPostAudioUrl } = require("./posts");
  await assert.rejects(getPostAudioUrl({ db: null, bucket: null, uid: "", postId: "post_identifier_001" }),
    error => error.code === "unauthenticated");
  await assert.rejects(getPostAudioUrl({ db: null, bucket: null, uid: "viewer", postId: "bad" }),
    error => error.code === "post_not_found");
});
