"""Opt-in single-room MediaMTX pilot. No public viewer grants or media proxy."""
import base64
import json
import os
import sys
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

MAX_BODY = 256 * 1024
POLL_SECONDS = 10


def room_id(value):
    if not isinstance(value, str) or len(value) != 36 or str(uuid.UUID(value)) != value:
        raise ValueError("canonical room UUID required")
    return value


def secret(name):
    value = os.environ.get(name, "")
    if not 32 <= len(value) <= 128 or not all(c.isascii() and (c.isalnum() or c in "-_") for c in value):
        raise ValueError(name + " requires a strong URL-safe secret")
    return value


def origin(value):
    p = urlsplit(value)
    if p.scheme != "https" or not p.hostname or p.username or p.password or p.path not in ("", "/") or p.query or p.fragment:
        raise ValueError("control API requires a fixed HTTPS origin")
    return value.rstrip("/")


def config(room, publisher, reader, observer):
    room_id(room)
    if len({publisher, reader, observer}) != 3:
        raise ValueError("publisher, reader and observer credentials must differ")
    def user(name, password, action, path=""):
        return {"user": name, "pass": password, "ips": [], "permissions": [{"action": action, "path": path}]}
    return {
        "logLevel": "warn", "authMethod": "internal",
        "authInternalUsers": [user("publisher", publisher, "publish", room),
                              user("preview", reader, "read", room),
                              user("observer", observer, "api")],
        "api": True, "apiAddress": ":9997", "rtmp": True, "rtmpAddress": ":1935",
        "hls": True, "hlsAddress": ":8888", "hlsVariant": "fmp4",
        "hlsAlwaysRemux": False, "hlsDirectory": "", "hlsSegmentCount": 7, "hlsSegmentDuration": "2s",
        "hlsSegmentMaxSize": "10M", "hlsAllowOrigins": [],
        "rtsp": False, "webrtc": False, "srt": False, "moq": False,
        "playback": False, "metrics": False, "pprof": False,
        "paths": {room: {"source": "publisher", "overridePublisher": False,
                         "alwaysAvailable": False, "record": False, "maxReaders": 2}},
    }


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


# No environment proxy or automatic redirect can forward private credentials.
_OPENER = build_opener(ProxyHandler({}), NoRedirect())


def json_request(url, headers, payload=None):
    body = None if payload is None else json.dumps(payload, separators=(",", ":")).encode()
    request = Request(url, data=body, headers={"Accept": "application/json", **headers})
    if body is not None:
        request.add_header("Content-Type", "application/json")
    try:
        with _OPENER.open(request, timeout=5) as res:
            raw = res.read(MAX_BODY + 1)
            if len(raw) > MAX_BODY:
                raise ValueError("response too large")
            result = json.loads(raw)
            if not isinstance(result, dict):
                raise ValueError("unexpected response")
            return res.status, result
    except HTTPError as exc:
        try:
            raw = exc.read(MAX_BODY + 1)
            value = json.loads(raw) if len(raw) <= MAX_BODY else {}
            return exc.code, value if isinstance(value, dict) else {}
        except (ValueError, UnicodeError):
            return exc.code, {}
        finally:
            exc.close()


@dataclass(frozen=True)
class Sample:
    source_id: str
    inbound: int
    monotonic: float


def sample(room, value, now):
    """Require a real connected RTMP publisher with compatible video/audio tracks."""
    if value.get("name") != room or value.get("online") is not True or value.get("available") is not True:
        return None
    source = value.get("source")
    if not isinstance(source, dict) or source.get("type") not in ("rtmpConn", "rtmpsConn"):
        return None
    sid = source.get("id")
    if not isinstance(sid, str) or not 1 <= len(sid) <= 128:
        return None
    tracks = value.get("tracks2")
    if not isinstance(tracks, list) or not 1 <= len(tracks) <= 8:
        return None
    codecs = [t.get("codec") for t in tracks if isinstance(t, dict)]
    if len(codecs) != len(tracks) or codecs.count("H264") != 1 or codecs.count("MPEG-4 Audio") > 1 or any(c not in ("H264", "MPEG-4 Audio") for c in codecs):
        return None
    count = value.get("inboundBytes")
    if type(count) is not int or not 0 <= count < 2**64:
        return None
    return Sample(sid, count, now)


def progressing(previous, current):
    return (previous is not None and current is not None
            and previous.source_id == current.source_id
            and 1 <= current.monotonic - previous.monotonic <= 25
            and current.inbound - previous.inbound >= 1024)


class Observer:
    def __init__(self, room, api_origin, observer_password, control_token, request=json_request):
        self.room = room_id(room)
        self.api_origin = origin(api_origin)
        self.local_headers = {"Authorization": "Basic " + base64.b64encode(("observer:" + observer_password).encode()).decode()}
        self.control_headers = {"X-Mobster-Ingest-Token": control_token}
        self.request = request
        self.previous = None
        self.started = False
        self.last_sequence = 0
        self.terminal = False

    def report(self, action):
        # Clock-based sequence survives ordinary process restart; server rejects
        # clock rollback or replay rather than renewing the lease.
        stamp = time.time_ns() // 1000
        sequence = max(stamp, self.last_sequence + 1)
        self.last_sequence = sequence
        observed = datetime.fromtimestamp(stamp / 1_000_000, timezone.utc).isoformat()
        url = self.api_origin + "/v1/live/control/rooms/" + self.room + "/events"
        status, result = self.request(url, self.control_headers, {
            "action": action, "sequence": sequence, "observedAt": observed})
        if status == 200 and result.get("roomId") == self.room:
            state = result.get("roomState")
            self.terminal = state in ("ended", "cancelled")
            self.started = state == "broadcasting"
            return "accepted"
        if status == 409 and result.get("code") == "live_room_conflict":
            return "conflict"
        if status in (401, 403, 404):
            raise RuntimeError("control credentials or room unavailable")
        return "unavailable"

    def tick(self):
        if self.terminal:
            return "terminal"
        code, value = self.request("http://127.0.0.1:9997/v3/paths/get/" + self.room, self.local_headers)
        current = sample(self.room, value, time.monotonic()) if code == 200 else None
        active = progressing(self.previous, current)
        self.previous = current
        if not active:
            # A missing/stalled source never extends its heartbeat. Do not infer
            # permanent termination from transient transport failures.
            return "waiting_for_media"
        action = "heartbeat" if self.started else "start"
        outcome = self.report(action)
        if action == "start" and outcome == "conflict":
            # Restart recovery only: backend still checks state and freshness.
            outcome = self.report("heartbeat")
        return outcome


def main():
    if os.environ.get("MOBSTER_LIVE_PILOT_ENABLED") != "true":
        raise SystemExit("pilot disabled")
    room = room_id(os.environ.get("MOBSTER_LIVE_ROOM_ID", ""))
    if len(sys.argv) == 3 and sys.argv[1] == "config":
        data = config(room, secret("MOBSTER_LIVE_PUBLISH_PASSWORD"),
                      secret("MOBSTER_LIVE_PREVIEW_PASSWORD"), secret("MOBSTER_LIVE_OBSERVER_PASSWORD"))
        # Exclusive create, private mode; no secrets on stdout.
        fd = os.open(sys.argv[2], os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return
    if sys.argv[1:] != ["observe"]:
        raise SystemExit("use config FILE or observe")
    worker = Observer(room, os.environ.get("MOBSTER_LIVE_CONTROL_ORIGIN", ""),
                      secret("MOBSTER_LIVE_OBSERVER_PASSWORD"), secret("MOBSTER_NATIVE_LIVE_INGEST_TOKEN"))
    while not worker.terminal:
        try:
            print("live_pilot=" + worker.tick(), flush=True)
        except (OSError, ValueError, RuntimeError) as exc:
            worker.previous = None
            print("live_pilot=unavailable", flush=True)
            if isinstance(exc, RuntimeError):
                raise SystemExit("check room and control authorization") from None
        time.sleep(POLL_SECONDS)


if __name__ == "__main__":
    main()
