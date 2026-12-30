"""Native, session-bound API routes. No legacy identity fallback for private operations."""
import base64
import hashlib
import hmac
import json
import os
import uuid
from contextvars import ContextVar
from http import HTTPStatus
from urllib.parse import parse_qs

viewer = ContextVar("mobster_viewer", default="")


def enabled(name):
    return os.environ.get("MOBSTER_" + name + "_ENABLED") == "true"


def uid(value):
    return str(uuid.UUID(str(value)))


def fingerprint(payload):
    return hashlib.sha256(json.dumps(payload, sort_keys=True, separators=(',', ':')).encode()).digest()


class Problem(Exception):
    def __init__(self, status=404, code="unavailable"):
        self.status, self.code = status, code


def check(ok, status=400, code="invalid_request"):
    if not ok:
        raise Problem(status, code)


def connection(factory):
    db = factory()
    if viewer.get() and enabled("ACCOUNT_PRIVACY"):
        try:
            with db.cursor() as c:
                c.execute("SELECT set_config('mobster.viewer',%s,true)", (viewer.get(),))
        except Exception:
            db.close()
            raise
    return db


def current_session(c, owner, token, confirm=False):
    c.execute("""SELECT s.session_id,coalesce(step_up_at>now()-interval '5 minutes',false)
        FROM fluxhub_auth_session s JOIN fluxhub_account a USING(account_id)
        WHERE s.account_id=%s AND access_token_sha256=%s AND revoked_at IS NULL
        AND access_expires_at>now() AND a.account_status='active'
        AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id)""",
              (owner, hashlib.sha256(token.encode("ascii")).digest()))
    row = c.fetchone()
    check(row, 401, "session_expired")
    check(not confirm or row[1], 403, "confirmation_required")
    return str(row[0])


def pair_lock(c, a, b):
    check(a != b)
    c.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s,0))",
              ("mobster:relationship:" + ":".join(sorted((a, b))),))


class Request:
    def __init__(self, api, environ, owner):
        self.api, self.env, self.owner = api, environ, owner
        self.method = environ["REQUEST_METHOD"]
        self.route = environ["PATH_INFO"].strip("/").split("/")
        self.path = "/".join(self.route)
        self.token = api._header(environ, "Authorization").split()[1]
        self.params = parse_qs(environ.get("QUERY_STRING", ""), max_num_fields=6)
        self.status = 200

    def body(self, *keys):
        data = self.api._read_json(self.env, 196608)
        check(not keys or set(data) <= set(keys))
        return data

    def operation(self):
        return uid(self.api._header(self.env, "Idempotency-Key"))

    def mac(self, raw):
        scope = (self.owner + "/" + self.path).encode()
        return hmac.digest(self.api.cursor_secret, scope + b"|" + raw, "sha256")

    def page(self, c, query, args, mapper):
        limit = int(self.params.get("limit", [20])[0])
        check(1 <= limit <= 50)
        offset = 0
        if "cursor" in self.params:
            data = base64.urlsafe_b64decode(self.params["cursor"][0])
            check(len(data) == 40 and hmac.compare_digest(data[8:], self.mac(data[:8])))
            offset = int.from_bytes(data[:8], "big")
        c.execute(query + " LIMIT %s OFFSET %s", (*args, limit + 1, offset))
        rows = c.fetchall()
        raw = (offset + limit).to_bytes(8, "big")
        cursor = base64.urlsafe_b64encode(raw + self.mac(raw)).decode() if len(rows)>limit else None
        return {"items": [mapper(*r) for r in rows[:limit]], "nextCursor": cursor}


def dm_pilot_accounts():
    """Explicit two- or three-account pilot. Invalid/unset configuration fails closed."""
    if not (enabled("DM") and enabled("DM_PILOT") and not enabled("DM_REVIEWED")):
        return frozenset()
    raw = os.environ.get("MOBSTER_DM_PILOT_ACCOUNTS", "").split(",")
    try:
        accounts = frozenset(uid(item.strip()) for item in raw)
    except (ValueError, TypeError, AttributeError):
        return frozenset()
    return accounts if 2 <= len(raw) == len(accounts) <= 3 else frozenset()


def dm_messaging_enabled(owner=None):
    return (enabled("DM") and enabled("DM_REVIEWED")) or owner in dm_pilot_accounts()


def capabilities(cursor, owner=None):
    from .story_service import available
    from .feature_activation import active
    from .signup_privacy import private_signup_available
    stories = available(cursor)
    privacy = enabled("ACCOUNT_PRIVACY") and enabled("FOLLOW_APPROVAL")
    return {"stories": stories, "storyUpload": stories and enabled("STORY_UPLOAD"),
            "privateAccounts": privacy, "privateEnrollment": privacy and private_signup_available(cursor),
            "messages": dm_messaging_enabled(owner) and active(cursor,"dm")}


def dispatch(api, environ, start, request_id):
    def error(status, code):
        return api._response(start, f"{status} {HTTPStatus(status).phrase}",
                             api._problem(request_id, status, code, HTTPStatus(status).phrase))
    try:
        owner = api._account_id(environ)
        check(owner, 401, "sign_in_required")
        req = Request(api, environ, owner)
        with api.connection_factory() as db, db.cursor() as c:
            req.session = current_session(c, owner, req.token)
            if req.path == "me/social-capabilities" and req.method == "GET":
                result = capabilities(c,owner)
            elif req.route[0] == "stories":
                from .story_service import handle
                result = handle(c, req)
            elif req.route[0] == "dm":
                from .dm_relay import handle
                from .feature_activation import active
                check(dm_messaging_enabled(owner) and active(c,"dm"), 503, "messaging_disabled")
                req.pilot_accounts = dm_pilot_accounts()
                result = handle(c, req)
            else:
                from .account_privacy import handle
                check(enabled("ACCOUNT_PRIVACY") and enabled("FOLLOW_APPROVAL"), 503, "privacy_disabled")
                result = handle(c, req)
        if callable(result):
            return result(start)
        return api._response(start, f"{req.status} {HTTPStatus(req.status).phrase}", result)
    except Problem as e:
        return error(e.status, e.code)
    except PermissionError:
        return error(401, "unauthorized")
    except (KeyError, ValueError, TypeError, IndexError, OverflowError):
        return error(400, "invalid_request")
    except Exception:
        return error(503, "ephemeral_unavailable")
