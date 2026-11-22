const { IdentityError } = require("./identity");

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

function createApiHandler({ verifyIdToken, claimUsername, getCurrentPublicProfile, updatePublicProfile, getPublicProfileByUsername, allowedOrigins = [] }) {
  const originSet = new Set(allowedOrigins);

  return async function mobsterApi(req, res) {
    const origin = getHeader(req, "Origin");
    res.set("Vary", "Origin");

    if (origin) {
      if (!originSet.has(origin)) {
        return json(res, 403, { error: { code: "origin_not_allowed", message: "This origin is not allowed." } });
      }
      res.set("Access-Control-Allow-Origin", origin);
      res.set("Access-Control-Allow-Methods", "GET, POST, PATCH, OPTIONS");
      res.set("Access-Control-Allow-Headers", "Authorization, Content-Type");
      res.set("Access-Control-Max-Age", "3600");
    }

    if (req.method === "OPTIONS") return res.status(204).send("");

    const path = String(req.path || req.url || "/").split("?")[0].replace(/\/$/, "") || "/";
    if (path === API_PREFIX + "/health") {
      if (req.method !== "GET") {
        res.set("Allow", "GET, OPTIONS");
        return json(res, 405, { error: { code: "method_not_allowed", message: "Method not allowed." } });
      }
      return json(res, 200, { data: { status: "ok", apiVersion: "v1" } });
    }

    const publicProfileMatch = path.match(/^\/v1\/profiles\/([^/]+)$/);
    if (publicProfileMatch) {
      if (req.method !== "GET") {
        res.set("Allow", "GET, OPTIONS");
        return json(res, 405, { error: { code: "method_not_allowed", message: "Method not allowed." } });
      }
      if (!getPublicProfileByUsername) {
        return json(res, 503, { error: { code: "unavailable", message: "Profile lookup is unavailable." } });
      }
      try {
        const username = decodeURIComponent(publicProfileMatch[1]);
        const profile = await getPublicProfileByUsername({ requestedUsername: username });
        return json(res, 200, { data: profile });
      } catch (error) {
        if (error instanceof IdentityError) {
          const status = error.code === "profile_not_found" ? 404 : 400;
          return json(res, status, { error: { code: error.code, message: error.message } });
        }
        return json(res, 500, { error: { code: "internal", message: "The request could not be completed." } });
      }
    }

    if ([API_PREFIX + "/me", API_PREFIX + "/me/username", API_PREFIX + "/me/profile"].includes(path)) {
      const isUsernameRoute = path.endsWith("/username");
      const isProfileRoute = path.endsWith("/profile");
      const allowedMethod = isUsernameRoute ? "POST" : (isProfileRoute ? null : "GET");
      const methodAllowed = isProfileRoute ? ["GET", "PATCH"].includes(req.method) : req.method === allowedMethod;
      if (!methodAllowed) {
        res.set("Allow", isProfileRoute ? "GET, PATCH, OPTIONS" : allowedMethod + ", OPTIONS");
        return json(res, 405, { error: { code: "method_not_allowed", message: "Method not allowed." } });
      }

      const authorization = String(getHeader(req, "Authorization"));
      const match = authorization.match(/^Bearer\s+([^\s]+)$/i);
      if (!match) {
        return json(res, 401, { error: { code: "unauthenticated", message: "A valid Mobster access token is required." } });
      }

      let claims;
      try {
        claims = await verifyIdToken(match[1], true);
      } catch (_) {
        return json(res, 401, { error: { code: "unauthenticated", message: "A valid Mobster access token is required." } });
      }
      if (!claims || typeof claims.uid !== "string" || !claims.uid) {
        return json(res, 401, { error: { code: "unauthenticated", message: "A valid Mobster access token is required." } });
      }

      if (!isUsernameRoute && !isProfileRoute) {
        return json(res, 200, { data: { principalId: claims.uid, authenticated: true } });
      }

      if (isProfileRoute && req.method === "GET") {
        if (!getCurrentPublicProfile) {
          return json(res, 503, { error: { code: "unavailable", message: "Profile retrieval is unavailable." } });
        }
        try {
          const result = await getCurrentPublicProfile({ uid: claims.uid });
          return json(res, 200, { data: result });
        } catch (error) {
          if (error instanceof IdentityError) {
            return json(res, error.code === "profile_not_found" ? 404 : 400,
              { error: { code: error.code, message: error.message } });
          }
          return json(res, 500, { error: { code: "internal", message: "The request could not be completed." } });
        }
      }

      if (isProfileRoute && req.method === "PATCH") {
        if (!updatePublicProfile || !req.body || typeof req.body !== "object" ||
            Array.isArray(req.body) || Object.keys(req.body).length === 0) {
          return json(res, 400, { error: { code: "invalid_request", message: "Provide profile fields to update." } });
        }
        try {
          const result = await updatePublicProfile({ uid: claims.uid, patch: req.body });
          return json(res, 200, { data: result });
        } catch (error) {
          if (error instanceof IdentityError) {
            const statuses = { profile_not_found: 404, invalid_profile: 400, invalid_display_name: 400,
              invalid_bio: 400, invalid_visibility: 400, invalid_discoverability: 400 };
            return json(res, statuses[error.code] || 400, {
              error: { code: error.code, message: error.message || "The profile could not be updated." }
            });
          }
          return json(res, 500, { error: { code: "internal", message: "The request could not be completed." } });
        }
      }

      if (!claimUsername || !req.body || typeof req.body !== "object" ||
          Array.isArray(req.body) || Object.keys(req.body).some((key) => key !== "username") ||
          typeof req.body.username !== "string") {
        return json(res, 400, { error: { code: "invalid_request", message: "Provide only a username field." } });
      }

      try {
        const result = await claimUsername({ uid: claims.uid, requestedUsername: req.body.username });
        return json(res, 200, { data: result });
      } catch (error) {
        if (error instanceof IdentityError) {
          const statuses = {
            invalid_username: 400,
            reserved_username: 400,
            username_taken: 409,
            username_change_cooldown: 429,
            profile_not_found: 404,
            unauthenticated: 401
          };
          const status = statuses[error.code] || 400;
          return json(res, status, {
            error: {
              code: error.code,
              message: error.message || "The username could not be saved."
            }
          });
        }
        return json(res, 500, { error: { code: "internal", message: "The request could not be completed." } });
      }
    }

    return json(res, 404, { error: { code: "not_found", message: "Route not found." } });
  };
}

module.exports = { createApiHandler };
