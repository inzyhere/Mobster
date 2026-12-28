"""Bounded metadata-only PeerTube discovery via the fixed Sepia Search API.

No arbitrary upstream URLs, stream resolution, download grants or guessed Shorts.
The existing database rate-limit middleware must protect this route.
"""
import ipaddress
import json
import os
import re
import uuid
from urllib.parse import urlencode, urlsplit, urlunsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from .provider_deduplication import DeduplicatingContinuation

ENDPOINT = "https://sepiasearch.org/api/v1/search/videos"
PAGE_SIZE = 20
MAX_PAGES = 10
MAX_BYTES = 1024 * 1024
LICENSES = {
    1: "by",
    2: "by-sa",
    7: "public-domain",
}


class VideoProviderUnavailable(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def source_url(value):
    """Display-only URL. Never use a federated result as an HTTP fetch target."""
    if not isinstance(value, str) or not 1 <= len(value) <= 2048:
        return None
    if any(ch.isspace() or ord(ch) < 32 or ch == "\\" for ch in value):
        return None
    try:
        p = urlsplit(value)
        host = p.hostname or ""
        if (p.scheme != "https" or p.username is not None or p.password is not None
                or p.port not in (None, 443) or not p.path.startswith("/")
                or not re.fullmatch(r"[a-z0-9.-]{1,253}", host)
                or "." not in host or host.endswith((".", ".local", ".localhost",
                    ".internal", ".test", ".invalid", ".onion", ".lan"))):
            return None
        try:
            ipaddress.ip_address(host)
            return None
        except ValueError:
            pass
        if not re.search(r"[a-z]", host.rsplit(".", 1)[-1]):
            return None
        return urlunsplit(("https", host, p.path, "", ""))
    except ValueError:
        return None


def text(value, size):
    return value.strip()[:size] if isinstance(value, str) else ""


def normalize_video(row, surface):
    # The search catalogue links to public publisher pages. Feed admission
    # and reuse decisions remain independent of a search listing.
    listing = surface == "search"
    if not isinstance(row, dict) or (not listing and row.get("nsfw") is not False):
        return None
    privacy = row.get("privacy")
    licence = row.get("licence")
    if (not isinstance(privacy, dict) or type(privacy.get("id")) is not int
            or privacy["id"] != 1 or row.get("blacklisted") or row.get("passwordProtected")):
        return None
    licence_id = licence.get("id") if isinstance(licence,dict) else None
    label = LICENSES.get(licence_id) if type(licence_id) is int else None
    if not listing and not label:
        return None
    # The provider index can be stale. Only explicit state evidence identifies
    # live candidates; never represent that evidence as a verified stream.
    state = row.get("state")
    state_id = state.get("id") if isinstance(state, dict) else None
    is_live = row.get("isLive")
    if listing:
        if type(is_live) is not bool or type(state_id) is not int or state_id != 1:
            return None
        live_state = "live" if is_live else "none"
    elif surface == "live":
        if is_live is not True or type(state_id) is not int or state_id not in (1, 4):
            return None
        live_state = "live" if state_id == 1 else "upcoming"
    elif surface == "home":
        if is_live is not False or (state_id is not None and state_id != 1):
            return None
        live_state = "none"
    else:
        return None
    page = source_url(row.get("url"))
    title = text(row.get("name"), 300)
    if not page or not title:
        return None
    try:
        native_id = str(uuid.UUID(str(row.get("uuid"))))
    except (ValueError, TypeError, AttributeError):
        return None
    account = row.get("account")
    creator = text(account.get("displayName"), 160) if isinstance(account, dict) else ""
    # PeerTube UUIDs are federated identities. Do not conflate these with
    # native catalogue UUIDs or allow them to resolve native playback grants.
    return {"id": "peertube:" + native_id, "provider": "peertube",
            "title": title, "creator": creator, "sourcePage": page,
            "creatorUrl": source_url(account.get("url")) if isinstance(account,dict) else None,
            "mediaType": "video", "liveState": live_state,
            "availabilityState": "unknown", "playbackPolicy": "source_page_only",
            "license": label, "licenseVerified": False}


def fetch_page(term, page, *, opener=None):
    start = (page - 1) * PAGE_SIZE
    params = urlencode({"search": term, "start": start, "count": PAGE_SIZE,
                        "sort": "-match", "nsfw": "false"})
    request = Request(ENDPOINT + "?" + params, headers={
        "Accept": "application/json", "User-Agent": "MobsterVideoDiscovery/1.0"})
    try:
        client = opener or build_opener(ProxyHandler({}), NoRedirect())
        with client.open(request, timeout=5) as response:
            if response.headers.get_content_type() != "application/json":
                raise ValueError("invalid content type")
            raw = response.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("oversized response")
        payload = json.loads(raw)
        if (not isinstance(payload, dict) or not isinstance(payload.get("data"), list)
                or len(payload["data"]) > PAGE_SIZE or type(payload.get("total")) is not int
                or payload["total"] < 0):
            raise ValueError("invalid provider payload")
        return payload
    except (OSError, ValueError, TypeError, OverflowError) as exc:
        raise VideoProviderUnavailable() from exc


def discover_video(secret, account, *, surface, term, cursor=None, session=None,
                   fetch=fetch_page, clock=None):
    if surface not in {"home", "live"}:
        raise ValueError("unsupported provider surface")
    if not isinstance(term, str) or any(ord(c) < 32 for c in term):
        raise ValueError("invalid query")
    term = " ".join(term.split()).casefold()
    if not 2 <= len(term) <= 100 or (cursor is None) != (session is None):
        raise ValueError("invalid query or continuation pair")
    if session is None:
        session = str(uuid.uuid4())
    else:
        try:
            if str(uuid.UUID(session)) != session:
                raise ValueError()
        except (ValueError, TypeError, AttributeError) as exc:
            raise ValueError("invalid provider session") from exc
    codec = DeduplicatingContinuation(secret, clock) if clock is not None else DeduplicatingContinuation(secret)
    scope = codec.scope("peertube-v2", surface, term, [account, session])
    page, seen = codec.resolve_page(cursor, scope) if cursor is not None else (1, set())
    if not 1 <= page <= MAX_PAGES:
        raise ValueError("provider continuation outside bounds")
    if os.environ.get("MOBSTER_VIDEO_PROVIDER_ENABLED", "false").strip().lower() != "true":
        raise VideoProviderUnavailable()
    payload = fetch(term, page)
    items = []
    for row in payload["data"][:PAGE_SIZE]:
        item = normalize_video(row, surface)
        if item and codec.accept(seen, item["id"], item["sourcePage"]):
            items.append(item)
    # Filtered pages may be empty. Advance on upstream rows, not eligible count.
    more = bool(payload["data"]) and page < MAX_PAGES and page * PAGE_SIZE < payload["total"]
    return {"provider": "peertube", "surface": surface, "feedSessionId": session,
            "items": items, "hasMore": more,
            "nextCursor": codec.issue_page(scope, page + 1, seen) if more else None}
