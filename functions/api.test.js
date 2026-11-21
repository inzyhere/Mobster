const test = require("node:test");
const assert = require("node:assert/strict");
const { createApiHandler } = require("./api");

function response() {
  return {
    statusCode: 200,
    headers: {},
    body: undefined,
    status(code) { this.statusCode = code; return this; },
    set(name, value) { this.headers[name] = value; return this; },
    send(body) { this.body = body; return this; }
  };
}

async function invoke(handler, { method = "GET", path = "/v1/health", headers = {} } = {}) {
  const res = response();
  await handler({ method, path, headers }, res);
  return { ...res, json: res.body ? JSON.parse(res.body) : null };
}

test("health endpoint is public and reports API version", async () => {
  const handler = createApiHandler({ verifyIdToken: async () => { throw new Error("must not be called"); } });
  const result = await invoke(handler);
  assert.equal(result.statusCode, 200);
  assert.deepEqual(result.json, { data: { status: "ok", apiVersion: "v1" } });
  assert.equal(result.headers["Cache-Control"], "no-store");
});

test("identity endpoint rejects requests without bearer token", async () => {
  const handler = createApiHandler({ verifyIdToken: async () => ({ uid: "unexpected" }) });
  const result = await invoke(handler, { path: "/v1/me" });
  assert.equal(result.statusCode, 401);
  assert.equal(result.json.error.code, "unauthenticated");
});

test("identity endpoint verifies revoked-token status and returns only principal id", async () => {
  let checkRevoked = false;
  const handler = createApiHandler({
    verifyIdToken: async (_token, check) => {
      checkRevoked = check;
      return { uid: "mobster-user-123", email: "private@example.invalid" };
    }
  });
  const result = await invoke(handler, {
    path: "/v1/me",
    headers: { authorization: "Bearer test-token" }
  });
  assert.equal(result.statusCode, 200);
  assert.equal(checkRevoked, true);
  assert.deepEqual(result.json, { data: { principalId: "mobster-user-123", authenticated: true } });
  assert.equal(JSON.stringify(result.json).includes("private@example.invalid"), false);
});

test("identity endpoint rejects invalid tokens", async () => {
  const handler = createApiHandler({ verifyIdToken: async () => { throw new Error("invalid"); } });
  const result = await invoke(handler, {
    path: "/v1/me",
    headers: { authorization: "Bearer bad-token" }
  });
  assert.equal(result.statusCode, 401);
});

test("unknown routes return a stable not-found error", async () => {
  const handler = createApiHandler({ verifyIdToken: async () => ({ uid: "unused" }) });
  const result = await invoke(handler, { path: "/v1/private-debug" });
  assert.equal(result.statusCode, 404);
  assert.equal(result.json.error.code, "not_found");
});

test("browser origins are denied unless explicitly allowlisted", async () => {
  const handler = createApiHandler({ verifyIdToken: async () => ({}), allowedOrigins: ["https://app.example.com"] });
  const denied = await invoke(handler, { headers: { origin: "https://evil.example" } });
  assert.equal(denied.statusCode, 403);
  const allowed = await invoke(handler, { headers: { origin: "https://app.example.com" } });
  assert.equal(allowed.statusCode, 200);
  assert.equal(allowed.headers["Access-Control-Allow-Origin"], "https://app.example.com");
});
