const { Timestamp, FieldValue } = require("firebase-admin/firestore");
const { createHash } = require("node:crypto");

const MOMENT_TTL_MS = 30_000;
const MAX_MOMENT_LIFETIME_MS = 90_000;
const MIN_CHANGE_INTERVAL_MS = 1_000;
const MIN_MOMENT_START_INTERVAL_MS = 4_000;

// These are expressive states, not approval/disapproval controls. Keep the
// vocabulary compact and revise it through product validation before UI freeze.
const EXPRESSIONS = new Set([
  "excited", "amused", "surprised", "curious",
  "confused", "appreciative", "disagreeing", "frustrated"
]);

class PulseError extends Error {
  constructor(code, message) {
    super(message);
    this.name = "PulseError";
    this.code = code;
  }
}

function validateStreamId(streamId) {
  if (typeof streamId !== "string" ||
      !/^[A-Za-z0-9_-]{1,160}$/.test(streamId)) {
    throw new PulseError("invalid_stream_id", "The live stream identifier is invalid.");
  }
  return streamId;
}

function validateExpression(expression) {
  if (typeof expression !== "string" || !EXPRESSIONS.has(expression)) {
    throw new PulseError("invalid_expression", "Choose a supported Pulse expression.");
  }
  return expression;
}

function activeMomentPayload(momentId, data) {
  return {
    momentId,
    streamId: data.streamId,
    expressionCounts: data.expressionCounts || {},
    participantCount: Number(data.participantCount || 0),
    startedAt: data.startedAt?.toDate?.()?.toISOString?.() || null,
    expiresAt: data.expiresAt?.toDate?.()?.toISOString?.() || null
  };
}

function createPulseService({ db, clock = () => Date.now() }) {
  if (!db) throw new TypeError("A Firestore database is required.");

  async function createPulseMoment({ uid, streamId, expression }) {
    validateStreamId(streamId);
    validateExpression(expression);
    if (typeof uid !== "string" || !uid) {
      throw new PulseError("unauthenticated", "Sign in to send a Pulse.");
    }

    const now = clock();
    const momentRef = db.collection("livePulseMoments").doc();
    const participantRef = momentRef.collection("participants").doc(uid);
    const rateLimitId = createHash("sha256").update(`${streamId}:${uid}`).digest("hex");
    const rateLimitRef = db.collection("livePulseRateLimits").doc(rateLimitId);
    const expiresAt = Timestamp.fromMillis(now + MOMENT_TTL_MS);
    const hardExpiresAt = Timestamp.fromMillis(now + MAX_MOMENT_LIFETIME_MS);

    await db.runTransaction(async tx => {
      const rateLimit = await tx.get(rateLimitRef);
      if (rateLimit.exists && now - rateLimit.data().lastStartedAt.toMillis() < MIN_MOMENT_START_INTERVAL_MS) {
        throw new PulseError("rate_limited", "Give your last Pulse a moment before starting another.");
      }
      tx.create(momentRef, {
        streamId,
        status: "active",
        startedAt: Timestamp.fromMillis(now),
        updatedAt: Timestamp.fromMillis(now),
        expiresAt,
        hardExpiresAt,
        participantCount: 1,
        expressionCounts: { [expression]: 1 }
      });
      tx.create(participantRef, {
        expression,
        createdAt: Timestamp.fromMillis(now),
        updatedAt: Timestamp.fromMillis(now),
        expiresAt: hardExpiresAt
      });
      tx.set(rateLimitRef, {
        lastStartedAt: Timestamp.fromMillis(now),
        expiresAt: Timestamp.fromMillis(now + MIN_MOMENT_START_INTERVAL_MS * 2)
      });
    });

    return activeMomentPayload(momentRef.id, {
      streamId, expressionCounts: { [expression]: 1 }, participantCount: 1,
      startedAt: Timestamp.fromMillis(now), expiresAt
    });
  }

  async function joinPulseMoment({ uid, streamId, momentId, expression }) {
    validateStreamId(streamId);
    validateExpression(expression);
    if (typeof uid !== "string" || !uid) {
      throw new PulseError("unauthenticated", "Sign in to join a Pulse.");
    }
    if (typeof momentId !== "string" || !/^[A-Za-z0-9_-]{1,160}$/.test(momentId)) {
      throw new PulseError("invalid_moment_id", "The Pulse moment identifier is invalid.");
    }

    const momentRef = db.collection("livePulseMoments").doc(momentId);
    const participantRef = momentRef.collection("participants").doc(uid);
    const now = clock();

    return db.runTransaction(async tx => {
      const [momentSnap, participantSnap] = await Promise.all([
        tx.get(momentRef), tx.get(participantRef)
      ]);
      if (!momentSnap.exists) throw new PulseError("moment_not_found", "This Pulse moment is no longer available.");
      const moment = momentSnap.data();
      if (moment.streamId !== streamId || moment.status !== "active" ||
          !moment.expiresAt || moment.expiresAt.toMillis() <= now) {
        throw new PulseError("moment_expired", "This Pulse moment has faded.");
      }

      const previous = participantSnap.exists ? participantSnap.data() : null;
      if (previous && now - previous.updatedAt.toMillis() < MIN_CHANGE_INTERVAL_MS) {
        throw new PulseError("rate_limited", "Wait a moment before changing your Pulse.");
      }

      const counts = { ...(moment.expressionCounts || {}) };
      if (previous?.expression && counts[previous.expression] > 0) {
        counts[previous.expression] -= 1;
        if (counts[previous.expression] === 0) delete counts[previous.expression];
      }
      counts[expression] = (counts[expression] || 0) + 1;

      const hardExpiry = moment.hardExpiresAt?.toMillis?.() || now + MAX_MOMENT_LIFETIME_MS;
      const nextExpiry = Math.min(now + MOMENT_TTL_MS, hardExpiry);
      const participantCount = Number(moment.participantCount || 0) + (previous ? 0 : 1);

      tx.set(participantRef, {
        expression,
        createdAt: previous?.createdAt || Timestamp.fromMillis(now),
        updatedAt: Timestamp.fromMillis(now),
        expiresAt: Timestamp.fromMillis(hardExpiry)
      });
      tx.update(momentRef, {
        expressionCounts: counts,
        participantCount,
        updatedAt: Timestamp.fromMillis(now),
        expiresAt: Timestamp.fromMillis(nextExpiry)
      });

      return activeMomentPayload(momentId, {
        ...moment, expressionCounts: counts, participantCount,
        expiresAt: Timestamp.fromMillis(nextExpiry)
      });
    });
  }

  async function leavePulseMoment({ uid, streamId, momentId }) {
    validateStreamId(streamId);
    if (typeof uid !== "string" || !uid) {
      throw new PulseError("unauthenticated", "Sign in to leave a Pulse.");
    }
    if (typeof momentId !== "string" || !/^[A-Za-z0-9_-]{1,160}$/.test(momentId)) {
      throw new PulseError("invalid_moment_id", "The Pulse moment identifier is invalid.");
    }

    const momentRef = db.collection("livePulseMoments").doc(momentId);
    const participantRef = momentRef.collection("participants").doc(uid);
    const now = clock();
    await db.runTransaction(async tx => {
      const [momentSnap, participantSnap] = await Promise.all([
        tx.get(momentRef), tx.get(participantRef)
      ]);
      if (!momentSnap.exists || !participantSnap.exists) return;
      const moment = momentSnap.data();
      if (moment.streamId !== streamId) throw new PulseError("moment_not_found", "This Pulse moment was not found.");
      const participant = participantSnap.data();

      // Expired or inactive moments are no longer part of the shared audience
      // state. Still remove this viewer's private participation record, but do
      // not write to an aggregate document that viewers can no longer observe.
      if (moment.status !== "active" || !moment.expiresAt ||
          moment.expiresAt.toMillis() <= now) {
        tx.delete(participantRef);
        return;
      }

      const counts = { ...(moment.expressionCounts || {}) };
      if (counts[participant.expression] > 0) {
        counts[participant.expression] -= 1;
        if (counts[participant.expression] === 0) delete counts[participant.expression];
      }
      const participantCount = Math.max(0, Number(moment.participantCount || 0) - 1);
      tx.delete(participantRef);
      tx.update(momentRef, {
        expressionCounts: counts,
        participantCount,
        updatedAt: FieldValue.serverTimestamp()
      });
    });
    return { momentId, left: true };
  }

  async function listActivePulseMoments({ streamId, limit = 8 }) {
    validateStreamId(streamId);
    const safeLimit = Number.isInteger(limit) ? Math.min(Math.max(limit, 1), 12) : 8;
    const now = Timestamp.fromMillis(clock());
    const snapshot = await db.collection("livePulseMoments")
      .where("streamId", "==", streamId)
      .where("status", "==", "active")
      .where("expiresAt", ">", now)
      .orderBy("expiresAt", "asc")
      .limit(safeLimit)
      .get();
    return {
      moments: snapshot.docs.map(doc => activeMomentPayload(doc.id, doc.data()))
    };
  }

  return { createPulseMoment, joinPulseMoment, leavePulseMoment, listActivePulseMoments };
}

module.exports = {
  createPulseService, PulseError, validateStreamId, validateExpression, EXPRESSIONS
};
