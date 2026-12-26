"""Opt-in local HLS edge for the MediaMTX pilot; never a generic URL proxy."""
import base64
import os
import re
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.request import Request

from .live_media_pilot import _OPENER, json_request, origin, room_id, secret

_GRANT = re.compile(r"[A-Za-z0-9_-]{43}")
_FILE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,119}\.(?:m3u8|mp4|m4s|ts)")
_MAX_PLAYLIST = 128 * 1024
_MAX_SEGMENT = 10 * 1024 * 1024
# The pilot uses ordinary fMP4 HLS, not LL-HLS, encryption or external renditions.
_TAGS = {
    "EXTM3U", "EXT-X-VERSION", "EXT-X-TARGETDURATION", "EXT-X-MEDIA-SEQUENCE",
    "EXT-X-DISCONTINUITY-SEQUENCE", "EXT-X-DISCONTINUITY", "EXT-X-INDEPENDENT-SEGMENTS",
    "EXT-X-PLAYLIST-TYPE", "EXT-X-START", "EXT-X-ENDLIST", "EXTINF",
    "EXT-X-PROGRAM-DATE-TIME", "EXT-X-STREAM-INF", "EXT-X-MAP", "EXT-X-GAP",
    "EXT-X-MEDIA", "EXT-X-BITRATE",
}
_URI = re.compile(r'(?:^|,)URI="([^"]+)"(?=,|$)')


def file_name(value):
    return isinstance(value, str) and _FILE.fullmatch(value) is not None


def validate_playlist(raw):
    """Only same-room relative media names; reject tags that introduce other URLs."""
    if len(raw) > _MAX_PLAYLIST:
        raise ValueError("playlist too large")
    text = raw.decode("utf-8", errors="strict")
    lines = text.splitlines()
    if not lines or lines[0] != "#EXTM3U":
        raise ValueError("invalid playlist")
    for line in lines:
        if not line:
            continue
        if line != line.strip() or any(ord(ch) < 32 or ord(ch) == 127 for ch in line):
            raise ValueError("invalid playlist line")
        if not line.startswith("#"):
            if not file_name(line):
                raise ValueError("unsafe playlist reference")
            continue
        tag, _, attrs = line[1:].partition(":")
        if tag not in _TAGS:
            raise ValueError("unsupported playlist tag")
        # URI-bearing attributes are accepted only on MAP and MEDIA tags.
        # No variables, escaped strings, URI templates or alternate origins.
        if tag in {"EXT-X-MAP", "EXT-X-MEDIA"}:
            matches = list(_URI.finditer(attrs))
            if attrs.count("URI=") != len(matches) or len(matches) > 1:
                raise ValueError("invalid playlist URI")
            if tag == "EXT-X-MAP" and not matches:
                raise ValueError("map URI required")
            if any(not file_name(match.group(1)) for match in matches):
                raise ValueError("unsafe playlist URI")
        elif "URI=" in attrs:
            raise ValueError("unexpected playlist URI")
    return raw


def upstream(room, name, password, *, trusted_cdn=False):
    # Room and basename have already been validated. No forwarded client headers,
    # redirects, query parameters, range requests or upstream cookies.
    room_id(room)
    if not file_name(name):
        raise ValueError("invalid media resource")
    url = "http://127.0.0.1:8888/" + room + "/" + name
    # MediaMTX 1.22+ supports a separate CDN secret for a trusted loopback
    # reverse proxy. The PUBLIC edge still authorizes every viewer/resource.
    # No downstream bearer token, cookie, query or redirect is forwarded.
    basic = base64.b64encode(("preview:" + password).encode()).decode("ascii")
    authorization = "Bearer " + password if trusted_cdn else "Basic " + basic
    request = Request(url, headers={"Authorization": authorization, "Accept-Encoding": "identity"})
    limit = _MAX_PLAYLIST if name.endswith(".m3u8") else _MAX_SEGMENT
    try:
        with _OPENER.open(request, timeout=5) as res:
            if res.status != 200 or res.headers.get("Content-Encoding", "identity").lower() != "identity":
                raise ValueError("invalid upstream response")
            declared = res.headers.get("Content-Length")
            if declared is not None and not 0 <= int(declared) <= limit:
                raise ValueError("oversized media resource")
            raw = res.read(limit + 1)
            if not raw or len(raw) > limit:
                raise ValueError("invalid media length")
            return 200, raw
    except HTTPError as exc:
        try:
            return (404 if exc.code == 404 else 503), b""
        finally:
            exc.close()


class LiveHlsEdge:
    def __init__(self, room, control_origin, edge_token, preview_password,
                 authorize=json_request, fetch=upstream, clock=lambda: datetime.now(timezone.utc)):
        self.room = room_id(room)
        self.origin = origin(control_origin)
        self.edge_token = edge_token
        self.preview_password = preview_password
        self.authorize = authorize
        self.fetch = fetch
        self.clock = clock

    @staticmethod
    def respond(start_response, code, body=b"", content_type="text/plain; charset=utf-8"):
        status = {200:"OK", 400:"Bad Request", 401:"Unauthorized", 403:"Forbidden",
                  404:"Not Found", 405:"Method Not Allowed", 429:"Too Many Requests",
                  503:"Service Unavailable"}[code]
        headers = [("Content-Type",content_type),("Content-Length",str(len(body))),
                   ("Cache-Control","private, no-store"),("X-Content-Type-Options","nosniff"),
                   ("Referrer-Policy","no-referrer")]
        start_response(f"{code} {status}",headers)
        return [body]

    def __call__(self, env, start_response):
        reply = lambda code, body=b"", mime="text/plain; charset=utf-8": self.respond(start_response, code, body, mime)
        if env.get("REQUEST_METHOD") != "GET":
            return reply(405)
        if env.get("QUERY_STRING") or env.get("HTTP_RANGE"):
            return reply(400)
        prefix = "/hls/" + self.room + "/"
        path = env.get("PATH_INFO","")
        if not path.startswith(prefix):
            return reply(404)
        name = path[len(prefix):]
        if not file_name(name):
            return reply(404)
        auth = env.get("HTTP_AUTHORIZATION","")
        token = auth[7:] if auth.startswith("Bearer ") else ""
        if not _GRANT.fullmatch(token):
            return reply(401)
        try:
            status, result = self.authorize(
                self.origin + "/v1/live/control/rooms/" + self.room + "/authorize/view",
                {"X-Mobster-Live-Edge-Token":self.edge_token},
                {"purpose":"view","grant":token})
            if status in (401,403,404):
                return reply(403)
            if status == 429:
                return reply(429)
            if status != 200 or result.get("allowed") is not True or result.get("roomId") != self.room or result.get("purpose") != "view":
                return reply(503)
            expiry = datetime.fromisoformat(result["expiresAt"].replace("Z","+00:00"))
            if expiry.tzinfo is None or expiry <= self.clock():
                return reply(403)
            status, body = self.fetch(self.room,name,self.preview_password)
            if status != 200:
                return reply(404 if status == 404 else 503)
            if expiry <= self.clock():
                return reply(403)
            if name.endswith(".m3u8"):
                return reply(200,validate_playlist(body),"application/vnd.apple.mpegurl")
            if not body or len(body) > _MAX_SEGMENT:
                return reply(503)
            mime = "video/mp2t" if name.endswith(".ts") else "video/mp4"
            return reply(200,body,mime)
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            return reply(503)


def create_app():
    if os.environ.get("MOBSTER_LIVE_HLS_EDGE_ENABLED") != "true":
        raise RuntimeError("protected HLS pilot disabled")
    edge = secret("MOBSTER_NATIVE_LIVE_EDGE_TOKEN")
    preview = secret("MOBSTER_LIVE_PREVIEW_PASSWORD")
    if edge == preview:
        raise ValueError("edge and preview credentials must differ")
    return LiveHlsEdge(os.environ.get("MOBSTER_LIVE_ROOM_ID",""),
        os.environ.get("MOBSTER_LIVE_CONTROL_ORIGIN",""),edge,preview)
