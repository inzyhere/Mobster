const API_PREFIX = "/v1";

function json(res, statusCode, body) {
  res.status(statusCode);
  res.set("Content-Type", "application/json; charset=utf-8");
  res.set("Cache-Control", "no-store");
  res.set("X-Content-Type-Options", "nosniff");
  res.set("Referrer-Policy", "no-referrer");
  return res.send(JSON.stringify(body));
}

function getHeader(req, name) {
  if (typeof req.get === "function") return req.get(name) || "";
  return (req.headers && (req.headers[name.toLowerCase()] || req.headers[name])) || "";
}

function createApiHandler({ verifyIdToken, allowedOrigins = [] }) {
  const originSet = new Set(allowedOrigins);

  return async function mobsterApi(req, res) {
    const origin = getHeader(req, "Origin");
    res.set("Vary", "Origin");

    if (origin) {
      if (!originSet.has(origin)) {
        return json(res, 403, { error: { code: "origin_not_allowed", message: "This origin is not allowed." } });
      }
      res.set("Access-Control-Allow-Origin", origin);
      res.set("Access-Control-Allow-Methods", "GET, OPTIONS");
      res.set("Access-Control-Allow-Headers", "Authorization, Content-Type");
      res.set("Access-Control-Max-Age", "3600");
    }

    if (req.method === "OPTIONS") {
      return res.status(204).send("");
    }

    const path = String(req.path || req.url || "/").split("?")[0].replace(/\/$/, "") || "/";
    if (path === API_PREFIX + "/health") {
      if (req.method !== "GET") {
        res.set("Allow", "GET, OPTIONS");
        return json(res, 405, { error: { code: "method_not_allowed", message: "Method not allowed." } });
      }
      return json(res, 200, { data: { status: "ok", apiVersion: "v1" } });
    }

    if (path === API_PREFIX + "/me") {
      if (req.method !== "GET") {
        res.set("Allow", "GET, OPTIONS");
        return json(res, 405, { error: { code: "method_not_allowed", message: "Method not allowed." } });
      }

      const authorization = String(getHeader(req, "Authorization"));
      const match = authorization.match(/^Bearer\s+([^\s]+)$/i);
      if (!match) {
        return json(res, 401, { error: { code: "unauthenticated", message: "A valid Mobster access token is required." } });
      }

      try {
        const claims = await verifyIdToken(match[1], true);
        if (!claims || typeof claims.uid !== "string" || !claims.uid) {
          return json(res, 401, { error: { code: "unauthenticated", message: "A valid Mobster access token is required." } });
        }
        return json(res, 200, { data: { principalId: claims.uid, authenticated: true } });
      } catch (_) {
        return json(res, 401, { error: { code: "unauthenticated", message: "A valid Mobster access token is required." } });
      }
    }

    return json(res, 404, { error: { code: "not_found", message: "Route not found." } });
  };
}

module.exports = { createApiHandler };
