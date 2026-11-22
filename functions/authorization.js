const { FieldValue } = require("firebase-admin/firestore");

const STAFF_ROLES = new Set(["manager", "employee"]);
const PERMISSION_PATTERN = /^[a-z][a-z0-9_-]*:[a-z][a-z0-9_-]*$/;
const MAX_PERMISSIONS = 80;

class AuthorizationError extends Error {
  constructor(code, message) {
    super(message);
    this.name = "AuthorizationError";
    this.code = code;
  }
}

function normalizePermissions(value) {
  if (!Array.isArray(value) || value.length > MAX_PERMISSIONS) {
    throw new AuthorizationError("invalid_permissions", "Provide a bounded list of explicit permissions.");
  }
  const permissions = [...new Set(value.map(item =>
    typeof item === "string" ? item.trim().toLowerCase() : ""
  ))];
  if (permissions.some(permission =>
    permission.length > 64 || !PERMISSION_PATTERN.test(permission) || permission === "admin:*"
  )) {
    throw new AuthorizationError("invalid_permissions", "Permissions must use explicit namespaced grants such as reports:read.");
  }
  return permissions.sort();
}

async function requirePermission({ db, uid, claims = {}, permission }) {
  if (!uid || typeof uid !== "string") {
    throw new AuthorizationError("unauthenticated", "Sign in is required.");
  }
  if (typeof permission !== "string" || !PERMISSION_PATTERN.test(permission)) {
    throw new AuthorizationError("invalid_permission", "A valid permission is required.");
  }
  if (claims?.admin === true) return { uid, role: "admin", permissions: ["*"] };

  const snapshot = await db.collection("staffMemberships").doc(uid).get();
  if (!snapshot.exists) {
    throw new AuthorizationError("permission_denied", "This account does not have staff access.");
  }
  const membership = snapshot.data();
  if (membership.status !== "active" || !STAFF_ROLES.has(membership.role)) {
    throw new AuthorizationError("permission_denied", "This staff membership is not active.");
  }
  let permissions;
  try {
    permissions = normalizePermissions(membership.permissions || []);
  } catch (_) {
    throw new AuthorizationError("permission_denied", "This staff membership has invalid permissions.");
  }
  if (!permissions.includes(permission)) {
    throw new AuthorizationError("permission_denied", "This account does not have the required permission.");
  }
  return { uid, role: membership.role, permissions };
}

async function setStaffMembership({ db, auth, actorUid, targetUid, role, permissions }) {
  if (!actorUid || !targetUid || typeof targetUid !== "string" || targetUid.length > 128) {
    throw new AuthorizationError("invalid_request", "A valid target account is required.");
  }
  if (!STAFF_ROLES.has(role)) {
    throw new AuthorizationError("invalid_role", "Staff role must be manager or employee.");
  }
  const grants = normalizePermissions(permissions);
  const actor = await auth.getUser(actorUid);
  if (actor.customClaims?.admin !== true) {
    throw new AuthorizationError("permission_denied", "Only a Mobster administrator can manage staff access.");
  }
  await auth.getUser(targetUid);

  const membershipRef = db.collection("staffMemberships").doc(targetUid);
  const auditRef = db.collection("staffMembershipAudit").doc();
  await db.runTransaction(async tx => {
    const existing = await tx.get(membershipRef);
    tx.set(membershipRef, {
      uid: targetUid,
      role,
      permissions: grants,
      status: "active",
      createdAt: existing.exists && existing.data().createdAt
        ? existing.data().createdAt
        : FieldValue.serverTimestamp(),
      updatedAt: FieldValue.serverTimestamp(),
      updatedBy: actorUid
    });
    tx.create(auditRef, {
      actorUid,
      targetUid,
      action: "staff_membership_assigned",
      previousRole: existing.exists ? existing.data().role || null : null,
      previousPermissions: existing.exists ? existing.data().permissions || [] : [],
      role,
      permissions: grants,
      createdAt: FieldValue.serverTimestamp()
    });
  });
  return { uid: targetUid, role, permissions: grants, status: "active" };
}

async function removeStaffMembership({ db, auth, actorUid, targetUid }) {
  if (!actorUid || !targetUid || typeof targetUid !== "string" || targetUid.length > 128) {
    throw new AuthorizationError("invalid_request", "A valid target account is required.");
  }
  const actor = await auth.getUser(actorUid);
  if (actor.customClaims?.admin !== true) {
    throw new AuthorizationError("permission_denied", "Only a Mobster administrator can manage staff access.");
  }
  const membershipRef = db.collection("staffMemberships").doc(targetUid);
  const auditRef = db.collection("staffMembershipAudit").doc();
  await db.runTransaction(async tx => {
    const existing = await tx.get(membershipRef);
    if (existing.exists) tx.delete(membershipRef);
    tx.create(auditRef, {
      actorUid,
      targetUid,
      action: "staff_membership_removed",
      previousRole: existing.exists ? existing.data().role : null,
      createdAt: FieldValue.serverTimestamp()
    });
  });
  return { uid: targetUid, removed: true };
}

module.exports = {
  AuthorizationError,
  STAFF_ROLES,
  normalizePermissions,
  requirePermission,
  setStaffMembership,
  removeStaffMembership
};
