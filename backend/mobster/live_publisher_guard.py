"""Local, grant-enforced MediaMTX 1.22.1 publisher admission and lease observer."""
import hmac
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from wsgiref.simple_server import make_server, WSGIRequestHandler

from .live_media_pilot import config, room_id, origin, secret, json_request, sample, progressing, Observer
from .native_live_grants import digest

POLL_SECONDS = 10
MAX_LEASES = 8


def eq(a, b):
    return isinstance(a, str) and len(a) <= 256 and hmac.compare_digest(a.encode(), b.encode())


def guarded_config(room, preview, observer, callback, *, tls=False):
    if len({preview, observer, callback}) != 3:
        raise ValueError("local secrets must be distinct")
    cfg = config(room, callback, preview, observer)
    cfg.pop("authInternalUsers")
    cfg.update(authMethod="http", authHTTPAddress="http://127.0.0.1:8896/auth/" + callback,
               authHTTPExclude=[], apiAddress="127.0.0.1:9997", rtmpAddress="127.0.0.1:1935",
               hlsAddress="127.0.0.1:8888", rtmpEncryption="no")
    if tls:
        # Local rehearsal only; cert/key are mounted read-only by separate Compose.
        cfg.update(rtmpEncryption="strict", rtmpsAddress="127.0.0.1:1936",
                   rtmpServerKey="/live-tls/server.key", rtmpServerCert="/live-tls/server.crt")
    return cfg


class PublisherGuard:
    def __init__(self, room, control_origin, edge_token, preview, observer, callback,
                 request=json_request, clock=lambda: datetime.now(timezone.utc)):
        self.room = room_id(room)
        self.origin = origin(control_origin)
        self.edge_token = edge_token
        self.preview = preview
        self.observer = observer
        self.callback = callback
        self.request = request
        self.clock = clock
        self.lock = threading.Lock()
        self.leases = {}

    def verify(self, token):
        try:
            digest(token)
            status, data = self.request(self.origin + "/v1/live/control/rooms/" + self.room + "/authorize/publish",
                {"X-Mobster-Live-Edge-Token": self.edge_token}, {"purpose":"publish","grant":token})
            if status != 200 or data.get("allowed") is not True or data.get("purpose") != "publish" or data.get("roomId") != self.room:
                return None
            expiry = datetime.fromisoformat(data["expiresAt"].replace("Z","+00:00"))
            if expiry.tzinfo is None or not self.clock() < expiry:
                return None
            # A native connection timer must always remain bounded, even if the
            # watchdog exits. No extension of an existing admission deadline.
            if (expiry - self.clock()).total_seconds() > 600:
                return None
            return expiry
        except (OSError, ValueError, TypeError, KeyError, AttributeError, OverflowError):
            return None

    def admit(self, payload):
        if not isinstance(payload, dict):
            return None
        action, user, password = payload.get("action"), payload.get("user"), payload.get("password")
        if action == "api":
            return {} if user == "observer" and eq(password,self.observer) else None
        if payload.get("path") != self.room:
            return None
        if action == "read":
            return {} if payload.get("protocol") == "hls" and user == "preview" and eq(password,self.preview) else None
        if action != "publish" or payload.get("protocol") != "rtmp" or user != "publisher":
            return None
        try:
            connection_id = room_id(payload.get("id"))
        except (ValueError, TypeError, AttributeError):
            return None
        expires = self.verify(password)
        if expires is None:
            return None
        with self.lock:
            now = self.clock()
            self.leases = {key: value for key,value in self.leases.items() if value[1] > now}
            existing = self.leases.get(connection_id)
            if existing is not None and existing[0] != password:
                return None
            if existing is None and len(self.leases) >= MAX_LEASES:
                return None
            if existing is not None:
                expires = min(expires, existing[1])
            self.leases[connection_id] = (password, expires)
        # MediaMTX v1.22.1 HTTP auth response supports expireAt, enforced by RTMP.
        return {"expireAt": expires.isoformat()}

    def allowed(self, connection_id):
        with self.lock:
            entry = self.leases.get(connection_id)
        if entry is None or entry[1] <= self.clock():
            return False
        expiry = self.verify(entry[0])
        if expiry is not None and self.clock() < min(expiry,entry[1]):
            with self.lock:
                return self.leases.get(connection_id) == entry
        with self.lock:
            if self.leases.get(connection_id) == entry:
                self.leases.pop(connection_id,None)
        return False

    def __call__(self, env, start_response):
        result = None
        try:
            if (env.get("REQUEST_METHOD") == "POST" and not env.get("QUERY_STRING")
                and eq(env.get("PATH_INFO"),"/auth/"+self.callback)
                and env.get("REMOTE_ADDR") == "127.0.0.1"):
                length = int(env.get("CONTENT_LENGTH") or "0")
                if 0 < length <= 8192:
                    raw = env["wsgi.input"].read(length)
                    if len(raw) == length:
                        result = self.admit(json.loads(raw))
        except (OSError, ValueError, TypeError, KeyError):
            pass
        body = b"" if result is None else json.dumps(result,separators=(",",":")).encode()
        start_response("403 Forbidden" if result is None else "200 OK",
                       [("Content-Type","application/json"),("Content-Length",str(len(body))),
                        ("Cache-Control","no-store")])
        return [body]


class GuardedObserver(Observer):
    def __init__(self, guard, ingest_token, *, ephemeral=False):
        super().__init__(guard.room,guard.origin,guard.observer,ingest_token,guard.request)
        self.guard = guard
        self.ephemeral=ephemeral
        self.missing_samples = 0

    def missing_source(self, code):
        self.previous = None
        # Two explicit local path/source absences terminate a known ephemeral
        # broadcast; transport errors alone never claim an authoritative finish.
        if code in (200, 404):
            self.missing_samples += 1
        else:
            self.missing_samples = 0
        from .native_live_control import ephemeral_camera_room
        slot = ephemeral_camera_room()
        if self.started and self.missing_samples >= 2 and (self.ephemeral or (slot and slot[0] == self.room)):
            outcome = self.report("end")
            if outcome == "conflict":
                # Owner may have already finished. Stop emitting room events.
                self.terminal = True
            return outcome
        return "waiting_for_media"

    def tick(self):
        code, value = self.request("http://127.0.0.1:9997/v3/paths/get/"+self.room,self.local_headers)
        if code != 200:
            return self.missing_source(code)
        source = value.get("source")
        if not isinstance(source,dict) or source.get("type") not in ("rtmpConn","rtmpsConn"):
            return self.missing_source(code)
        self.missing_samples = 0
        try:
            sid = room_id(source.get("id"))
        except (ValueError,TypeError,AttributeError):
            self.previous = None
            return "invalid_source"
        # Check even if codecs/byte growth are not yet sufficient for a heartbeat.
        if self.terminal or not self.guard.allowed(sid):
            self.previous = None
            protocol = "rtmps" if source["type"] == "rtmpsConn" else "rtmp"
            status,_ = self.request("http://127.0.0.1:9997/v3/"+protocol+"/conns/kick/"+sid,self.local_headers,{})
            return "publisher_disconnected" if status in (200,404) else "disconnect_unconfirmed"
        current = sample(self.room,value,time.monotonic())
        active = progressing(self.previous,current)
        self.previous = current
        if not active:
            return "waiting_for_media"
        action = "heartbeat" if self.started else "start"
        result = self.report(action)
        if action == "start" and result == "conflict":
            result = self.report("heartbeat")
        return result


class QuietHandler(WSGIRequestHandler):
    def log_message(self, *args):
        # Callback paths, credentials and connection query strings are sensitive.
        pass


def main():
    if os.environ.get("MOBSTER_LIVE_PUBLISHER_GUARD_ENABLED") != "true":
        raise SystemExit("publisher guard disabled")
    room = room_id(os.environ.get("MOBSTER_LIVE_ROOM_ID",""))
    preview = secret("MOBSTER_LIVE_PREVIEW_PASSWORD")
    observer = secret("MOBSTER_LIVE_OBSERVER_PASSWORD")
    callback = secret("MOBSTER_LIVE_AUTH_CALLBACK_SECRET")
    tls = os.environ.get("MOBSTER_LIVE_PUBLISHER_TLS_ENABLED") == "true"
    cfg = guarded_config(room,preview,observer,callback,tls=tls)
    if len(sys.argv)==3 and sys.argv[1]=="config":
        fd = os.open(sys.argv[2],os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w",encoding="utf-8") as f:
            json.dump(cfg,f,indent=2)
        return
    if sys.argv[1:] != ["serve"]:
        raise SystemExit("use config FILE or serve")
    edge = secret("MOBSTER_NATIVE_LIVE_EDGE_TOKEN")
    ingest = secret("MOBSTER_NATIVE_LIVE_INGEST_TOKEN")
    if len({preview,observer,callback,edge,ingest}) != 5:
        raise SystemExit("all control credentials must differ")
    guard = PublisherGuard(room,os.environ.get("MOBSTER_LIVE_CONTROL_ORIGIN",""),edge,preview,observer,callback)
    worker = GuardedObserver(guard,ingest)
    server = make_server("127.0.0.1",8896,guard,handler_class=QuietHandler)
    thread = threading.Thread(target=server.serve_forever,daemon=True)
    thread.start()
    try:
        while thread.is_alive():
            try:
                print("publisher_guard="+worker.tick(),flush=True)
            except (OSError,ValueError,RuntimeError,TypeError,AttributeError):
                worker.previous = None
                print("publisher_guard=unavailable",flush=True)
            time.sleep(POLL_SECONDS)
    finally:
        server.shutdown()
        server.server_close()


if __name__ == "__main__":
    main()
