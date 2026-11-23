const test = require("node:test");
const assert = require("node:assert/strict");
const { listNotifications, markNotificationRead, deleteNotification } = require("./notifications");

function notificationDb(seed = {}) {
  const rows = new Map(Object.entries(seed));
  const ref = id => ({
    id,
    async get() { const value = rows.get(id); return { exists: !!value, data: () => value }; }
  });
  return {
    rows,
    collection(name) {
      if (name === "accountDeletionJobs") return { doc: id => ref("deletion:" + id) };
      if (name !== "notifications") throw new Error("Unexpected collection " + name);
      return {
        doc: id => ref(id),
        where(field, op, value) {
          assert.equal(field, "recipientUid"); assert.equal(op, "==");
          const query = {
            orderBy(fieldName, direction) { assert.equal(fieldName, "createdAt"); assert.equal(direction, "desc"); return this; },
            startAfter(cursor) { this.cursor = cursor.id; return this; },
            limit(n) { this.max = n; return this; },
            async get() {
              const docs = [...rows.entries()].filter(([id, row]) =>
                !id.startsWith("deletion:") && row.recipientUid === value)
                .sort((a,b) => new Date(b[1].createdAt) - new Date(a[1].createdAt));
              const offset = this.cursor ? docs.findIndex(([id]) => id === this.cursor) + 1 : 0;
              return { docs: docs.slice(offset, offset + this.max).map(([id,data]) => ({ id, data: () => data })) };
            }
          };
          return query;
        }
      };
    },
    async runTransaction(callback) {
      const writes = [];
      const tx = {
        async get(documentRef) {
          const value = rows.get(documentRef.id);
          return { exists: !!value, data: () => value };
        },
        update(documentRef, value) { writes.push(["update", documentRef.id, value]); },
        delete(documentRef) { writes.push(["delete", documentRef.id]); }
      };
      const result = await callback(tx);
      for (const [kind,id,value] of writes) {
        if (kind === "delete") rows.delete(id);
        else rows.set(id, { ...rows.get(id), ...value });
      }
      return result;
    }
  };
}

test("notification inbox is recipient-scoped, projected and paginated", async () => {
  const db = notificationDb({
    n1: { recipientUid: "alice", actorUid: "bob", type: "post_comment", preview: "Hello", createdAt: "2026-01-02T00:00:00Z" },
    n2: { recipientUid: "alice", actorUid: "carol", type: "post_like", createdAt: "2026-01-01T00:00:00Z", secret: "never returned" },
    n3: { recipientUid: "other", actorUid: "mallory", type: "follow", createdAt: "2026-01-03T00:00:00Z" }
  });
  const page = await listNotifications({ db, uid: "alice", limit: 1 });
  assert.equal(page.items.length, 1);
  assert.equal(page.items[0].id, "n1");
  assert.equal(page.nextCursor, "n1");
  assert.equal(page.unreadCountInPage, 1);
  assert.equal("secret" in page.items[0], false);
  const next = await listNotifications({ db, uid: "alice", cursor: "n1", limit: 1 });
  assert.equal(next.items[0].id, "n2");
});

test("notification read and delete operations enforce ownership", async () => {
  const db = notificationDb({
    n1: { recipientUid: "alice", type: "follow", createdAt: new Date() },
    n2: { recipientUid: "bob", type: "follow", createdAt: new Date() }
  });
  assert.deepEqual(await markNotificationRead({ db, uid: "alice", notificationId: "n1", read: true }), { id: "n1", read: true });
  assert.ok(db.rows.get("n1").readAt instanceof Date);
  await assert.rejects(markNotificationRead({ db, uid: "alice", notificationId: "n2", read: false }),
    error => error.code === "notification_not_found");
  assert.deepEqual(await deleteNotification({ db, uid: "alice", notificationId: "n1" }), { id: "n1", deleted: true });
  assert.equal(db.rows.has("n1"), false);
});

test("notification inbox rejects invalid pagination and deletion-locked accounts", async () => {
  const db = notificationDb({ "deletion:alice": { status: "in_progress" } });
  await assert.rejects(listNotifications({ db, uid: "alice", limit: 51 }), error => error.code === "invalid_limit");
  await assert.rejects(listNotifications({ db, uid: "alice" }), error => error.code === "account_deletion_in_progress");
});
