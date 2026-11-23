const { FieldValue } = require("firebase-admin/firestore");
const { IdentityError, normalizeUsername } = require("./identity");

const MAX_TEXT_LENGTH = 2000;
const MAX_AUDIO_BYTES = 25 * 1024 * 1024;
const AUDIO_TYPES = new Set([
  "audio/aac", "audio/flac", "audio/mp4", "audio/mpeg", "audio/ogg",
  "audio/opus", "audio/wav", "audio/webm", "audio/x-wav"
]);
const POST_ID_PATTERN = /^[A-Za-z0-9_-]{16,80}$/;

function hasAudioSignature(contentType, header) {
  if (!Buffer.isBuffer(header) || header.length < 4) return false;
  const ascii = header.toString("ascii");
  switch (contentType) {
    case "audio/aac":
      return header[0] === 0xff && (header[1] & 0xf6) === 0xf0;
    case "audio/flac":
      return ascii.startsWith("fLaC");
    case "audio/mp4":
      return ascii.slice(4, 8) === "ftyp";
    case "audio/mpeg":
      return ascii.startsWith("ID3") ||
        (header[0] === 0xff && (header[1] & 0xe0) === 0xe0);
    case "audio/ogg":
    case "audio/opus":
      return ascii.startsWith("OggS");
    case "audio/wav":
    case "audio/x-wav":
      return ascii.startsWith("RIFF") && ascii.slice(8, 12) === "WAVE";
    case "audio/webm":
      return header[0] === 0x1a && header[1] === 0x45 &&
        header[2] === 0xdf && header[3] === 0xa3;
    default:
      return false;
  }
}
const fail = (code, message) => new IdentityError(code, message);

function activeDeletion(data) {
  return data && (data.status !== "retryable" || data.recoveryFailed === true);
}

async function assertActorActive(tx, db, uid) {
  const deletion = await tx.get(db.collection("accountDeletionJobs").doc(uid));
  if (deletion.exists && activeDeletion(deletion.data())) {
    throw fail("account_deletion_in_progress", "This account is being deleted.");
  }
}

async function resolveProfile(db, username, viewerUid) {
  const normalized = normalizeUsername(username);
  const reservation = await db.collection("usernameReservations").doc(normalized).get();
  if (!reservation.exists || typeof reservation.data().uid !== "string") {
    throw fail("profile_not_found", "Profile not found.");
  }
  const uid = reservation.data().uid;
  const profile = await db.collection("publicProfiles").doc(uid).get();
  if (!profile.exists || profile.data().username !== normalized ||
      (uid !== viewerUid && profile.data().discoverable !== true)) {
    throw fail("profile_not_found", "Profile not found.");
  }
  const deletion = await db.collection("accountDeletionJobs").doc(uid).get();
  if (deletion.exists && activeDeletion(deletion.data())) {
    throw fail("profile_not_found", "Profile not found.");
  }
  return { uid, profile: profile.data() };
}

function iso(value) {
  return value && typeof value.toDate === "function" ? value.toDate().toISOString() : null;
}

async function createPost({ db, bucket, uid, type, text = "", postId, mediaPath }) {
  if (!uid) throw fail("unauthenticated", "Sign in is required.");
  if (!["text", "voice", "audio"].includes(type)) {
    throw fail("invalid_post_type", "Posts support text, Mobster voice recordings, or uploaded audio only.");
  }
  if (typeof postId !== "string" || !POST_ID_PATTERN.test(postId)) {
    throw fail("invalid_post_id", "A valid post ID is required.");
  }
  if (typeof text !== "string" || text.length > MAX_TEXT_LENGTH ||
      (type === "text" && !text.trim()) ||
      (type !== "text" && text.trim().length > 500)) {
    throw fail("invalid_post_text", "Post text must be within the allowed length.");
  }

  let mediaMetadata = null;
  if (type === "text") {
    if (mediaPath !== undefined && mediaPath !== null && mediaPath !== "") {
      throw fail("invalid_post_media", "Text posts cannot include media attachments.");
    }
  } else {
    const expectedPath = `userPosts/${uid}/${postId}/media`;
    if (mediaPath !== expectedPath || !bucket) {
      throw fail("invalid_post_media", "Audio must be uploaded to the post's own Mobster audio path.");
    }
    try {
      const file = bucket.file(expectedPath);
      const [metadata] = await file.getMetadata();
      const size = Number(metadata.size);
      const contentType = String(metadata.contentType || "").toLowerCase().split(";")[0].trim();
      const custom = metadata.metadata || {};
      if (!Number.isSafeInteger(size) || size <= 0 || size > MAX_AUDIO_BYTES ||
          !AUDIO_TYPES.has(contentType) || custom.ownerUid !== uid || custom.postId !== postId) {
        throw fail("invalid_post_media", "The uploaded file is not an allowed Mobster audio attachment.");
      }
      const [header] = await file.download({ start: 0, end: 15 });
      if (!hasAudioSignature(contentType, header)) {
        throw fail("invalid_post_media", "The uploaded file content does not match a supported audio format.");
      }
      mediaMetadata = { size, contentType };
    } catch (error) {
      if (error instanceof IdentityError) throw error;
      throw fail("invalid_post_media", "The audio upload could not be verified. Upload it again.");
    }
  }

  const postRef = db.collection("posts").doc(postId);
  await db.runTransaction(async tx => {
    await assertActorActive(tx, db, uid);
    const profileRef = db.collection("publicProfiles").doc(uid);
    const [profile, existing] = await Promise.all([tx.get(profileRef), tx.get(postRef)]);
    if (!profile.exists) {
      throw fail("profile_not_found", "Set up a discoverable profile before posting.");
    }
    if (existing.exists) throw fail("post_already_exists", "This post has already been published.");
    tx.create(postRef, {
      authorUid: uid,
      type,
      text: text.trim(),
      mediaPath: mediaMetadata ? mediaPath : null,
      mediaSize: mediaMetadata ? mediaMetadata.size : null,
      mediaContentType: mediaMetadata ? mediaMetadata.contentType : null,
      status: "published",
      createdAt: FieldValue.serverTimestamp(),
      updatedAt: FieldValue.serverTimestamp()
    });
  });
  return { postId, type, text: text.trim(), mediaPath: mediaMetadata ? mediaPath : null, mediaContentType: mediaMetadata ? mediaMetadata.contentType : null, mediaSize: mediaMetadata ? mediaMetadata.size : null, status: "published" };
}

async function listPosts({ db, uid, requestedUsername, cursor = null, limit = 20 }) {
  if (!uid) throw fail("unauthenticated", "Sign in is required.");
  const target = await resolveProfile(db, requestedUsername, uid);
  const own = target.uid === uid;
  const [blockedByViewer, blockedViewer, follow, deletion] = await Promise.all([
    db.collection("blockEdges").doc(uid + "__" + target.uid).get(),
    db.collection("blockEdges").doc(target.uid + "__" + uid).get(),
    db.collection("followEdges").doc(uid + "__" + target.uid).get(),
    db.collection("accountDeletionJobs").doc(uid).get()
  ]);
  if (deletion.exists && activeDeletion(deletion.data())) {
    throw fail("account_deletion_in_progress", "This account is being deleted.");
  }
  if (blockedByViewer.exists || blockedViewer.exists) {
    throw fail("profile_not_found", "Profile not found.");
  }
  if (!own && target.profile.visibility !== "public" && !follow.exists) {
    throw fail("profile_not_found", "Profile not found.");
  }

  const pageSize = Math.max(1, Math.min(Number.isInteger(limit) ? limit : 20, 30));
  let query = db.collection("posts").where("authorUid", "==", target.uid)
    .where("status", "==", "published").orderBy("createdAt", "desc").limit(pageSize + 1);
  if (cursor) {
    if (typeof cursor !== "string" || cursor.length > 120) {
      throw fail("invalid_cursor", "The post page cursor is invalid.");
    }
    const cursorDoc = await db.collection("posts").doc(cursor).get();
    if (!cursorDoc.exists || cursorDoc.data().authorUid !== target.uid) {
      throw fail("invalid_cursor", "The post page cursor is invalid.");
    }
    query = query.startAfter(cursorDoc);
  }
  const snapshot = await query.get();
  const hasMore = snapshot.docs.length > pageSize;
  const docs = snapshot.docs.slice(0, pageSize);
  return {
    profile: {
      username: target.profile.username,
      displayName: target.profile.displayName || "",
      photoPath: target.profile.photoPath || ""
    },
    posts: docs.map(doc => {
      const row = doc.data();
      return {
        postId: doc.id,
        type: row.type,
        text: row.text || "",
        mediaPath: row.mediaPath || null,
        mediaContentType: row.mediaContentType || null,
        mediaSize: row.mediaSize || null,
        createdAt: iso(row.createdAt)
      };
    }),
    nextCursor: hasMore && docs.length ? docs[docs.length - 1].id : null
  };
}

async function deletePost({ db, bucket, uid, postId }) {
  if (!uid) throw fail("unauthenticated", "Sign in is required.");
  if (typeof postId !== "string" || !POST_ID_PATTERN.test(postId)) {
    throw fail("invalid_post_id", "A valid post ID is required.");
  }
  const ref = db.collection("posts").doc(postId);
  let mediaPath = null;
  await db.runTransaction(async tx => {
    await assertActorActive(tx, db, uid);
    const post = await tx.get(ref);
    if (!post.exists || post.data().authorUid !== uid) {
      throw fail("post_not_found", "Post not found.");
    }
    mediaPath = post.data().mediaPath || null;
    tx.delete(ref);
  });
  if (mediaPath && bucket) {
    await bucket.file(mediaPath).delete({ ignoreNotFound: true }).catch(error => {
      // The document is already deleted; a retryable orphan cleanup is safer
      // than restoring a post whose media may already be gone.
      console.error("Mobster post media cleanup failed.", { postId, code: error && error.code });
    });
  }
  return { deleted: true, postId };
}

async function reportPost({ db, uid, postId, reason, details = "" }) {
  if (!uid) throw fail("unauthenticated", "Sign in is required.");
  if (typeof postId !== "string" || !POST_ID_PATTERN.test(postId)) {
    throw fail("post_not_found", "Post not found.");
  }
  const allowedReasons = new Set(["spam", "harassment", "impersonation", "harmful_content", "other"]);
  if (typeof reason !== "string" || !allowedReasons.has(reason)) {
    throw fail("invalid_report_reason", "Choose a valid report reason.");
  }
  if (typeof details !== "string" || details.trim().length > 500) {
    throw fail("invalid_report_details", "Report details must be 500 characters or fewer.");
  }
  return db.runTransaction(async tx => {
    await assertActorActive(tx, db, uid);
    const postRef = db.collection("posts").doc(postId);
    const reportRef = db.collection("postReports").doc(uid + "__" + postId);
    const [post, existingReport] = await Promise.all([tx.get(postRef), tx.get(reportRef)]);
    if (!post.exists || post.data().status !== "published" || post.data().authorUid === uid) {
      throw fail("post_not_found", "Post not found.");
    }
    if (existingReport.exists) return { status: "already_received" };
    tx.create(reportRef, {
      reporterUid: uid,
      reportedUid: post.data().authorUid,
      postId,
      reason,
      details: details.trim(),
      status: "open",
      createdAt: FieldValue.serverTimestamp()
    });
    return { status: "received" };
  });
}

async function getPostAudioUrl({ db, bucket, uid, postId, now = Date.now }) {
  if (!uid) throw fail("unauthenticated", "Sign in is required.");
  if (typeof postId !== "string" || !POST_ID_PATTERN.test(postId)) {
    throw fail("post_not_found", "Post not found.");
  }
  const postRef = db.collection("posts").doc(postId);
  const postSnapshot = await postRef.get();
  if (!postSnapshot.exists || postSnapshot.data().status !== "published") {
    throw fail("post_not_found", "Post not found.");
  }
  const post = postSnapshot.data();
  const authorUid = post.authorUid;
  const expectedPath = `userPosts/${authorUid}/${postId}/media`;
  if (!authorUid || post.mediaPath !== expectedPath || !bucket) {
    throw fail("post_audio_unavailable", "This post has no playable audio.");
  }
  const [viewerDeletion, authorDeletion, profile, viewerBlock, authorBlock, follow] = await Promise.all([
    db.collection("accountDeletionJobs").doc(uid).get(),
    db.collection("accountDeletionJobs").doc(authorUid).get(),
    db.collection("publicProfiles").doc(authorUid).get(),
    db.collection("blockEdges").doc(uid + "__" + authorUid).get(),
    db.collection("blockEdges").doc(authorUid + "__" + uid).get(),
    db.collection("followEdges").doc(uid + "__" + authorUid).get()
  ]);
  if ((viewerDeletion.exists && activeDeletion(viewerDeletion.data()))) {
    throw fail("account_deletion_in_progress", "This account is being deleted.");
  }
  if ((authorDeletion.exists && activeDeletion(authorDeletion.data())) || !profile.exists) {
    throw fail("post_not_found", "Post not found.");
  }
  const owner = uid === authorUid;
  const author = profile.data();
  if (!owner && (viewerBlock.exists || authorBlock.exists || author.discoverable !== true ||
      (author.visibility !== "public" && !follow.exists))) {
    throw fail("post_not_found", "Post not found.");
  }
  const file = bucket.file(expectedPath);
  try {
    await file.getMetadata();
    const expiresAt = now() + 60 * 60 * 1000;
    const [url] = await file.getSignedUrl({ action: "read", expires: expiresAt });
    return { url, expiresAt };
  } catch (_) {
    throw fail("post_audio_unavailable", "This post's audio is temporarily unavailable.");
  }
}

module.exports = { createPost, listPosts, deletePost, reportPost, getPostAudioUrl, MAX_TEXT_LENGTH, MAX_AUDIO_BYTES, AUDIO_TYPES, hasAudioSignature };
