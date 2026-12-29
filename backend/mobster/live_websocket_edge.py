"""Bounded single-room HTTPS/WSS MediaMTX edge; plaintext RTMP stays loopback-only.

The rehearsal mode is a fixed, expiring, private test grant pair with no
production DB writes or observer events. Operational mode MUST authenticate
every publisher/viewer against Mobster's trusted live control API. No recording,
replay, arbitrary TCP targets, or direct public RTMP ports are exposed.
"""
import asyncio
import base64
import json
import os
import subprocess
import tempfile
import threading
import time
from datetime import datetime, timedelta, timezone
from contextlib import suppress
from wsgiref.simple_server import make_server

from .live_media_pilot import json_request, room_id, secret
from .live_publisher_guard import GuardedObserver, PublisherGuard, QuietHandler, guarded_config, eq
from .live_hls_edge import LiveHlsEdge, upstream
from .native_live_grants import digest

MAX_MESSAGE = 64 * 1024
MAX_REHEARSAL_INGRESS = 16 * 1024 * 1024
MAX_REHEARSAL_EGRESS = 64 * 1024 * 1024
MAX_PILOT_INGRESS = 96 * 1024 * 1024
MAX_PILOT_EGRESS = 256 * 1024 * 1024
MAX_LEASE_SECONDS = 600


class ByteBudget:
    def __init__(self, limit):
        self.remaining = limit
        self.lock = threading.Lock()
    def reserve(self, size):
        with self.lock:
            if size < 0 or size > self.remaining:
                return False
            self.remaining -= size
            return True


def headers(scope):
    result = {}
    for key, value in scope.get("headers", []):
        name = key.lower()
        if name in result and name in {b"authorization", b"range"}:
            return {}
        result[name] = value.decode("latin-1")
    return result


def bearer(scope):
    raw = headers(scope).get(b"authorization", "")
    token = raw[7:] if raw.startswith("Bearer ") else ""
    try:
        digest(token)
    except ValueError:
        return None
    return token


class Rehearsal:
    """Private, expiring synthetic-only verification. No account/production auth."""
    def __init__(self, room, publisher, viewer, expires, clock=lambda:datetime.now(timezone.utc)):
        self.room = room_id(room)
        digest(publisher); digest(viewer)
        if publisher == viewer or expires.tzinfo is None:
            raise ValueError("invalid rehearsal grant configuration")
        self.publisher, self.viewer, self.expires, self.clock = publisher, viewer, expires, clock
    def authorize(self, url, hdr, payload):
        now = self.clock()
        if now >= self.expires:
            return 403, {}
        role = payload.get("purpose")
        expected = self.publisher if role == "publish" else self.viewer if role == "view" else ""
        if not expected or not eq(payload.get("grant"),expected):
            return 403, {}
        return 200, {"allowed": True, "roomId":self.room,"purpose":role,
                     "expiresAt":min(self.expires,now+timedelta(seconds=MAX_LEASE_SECONDS)).isoformat()}


class LiveWebsocketEdge:
    def __init__(self, room, guard, hls, health, *, rehearsal=False,
                 connect=asyncio.open_connection, clock=lambda:datetime.now(timezone.utc)):
        self.room = room_id(room)
        self.guard, self.hls, self.health, self.connect, self.clock = guard,hls,health,connect,clock
        self.rehearsal = rehearsal
        self.ingress = ByteBudget(MAX_REHEARSAL_INGRESS if rehearsal else MAX_PILOT_INGRESS)
        self.egress = ByteBudget(MAX_REHEARSAL_EGRESS if rehearsal else MAX_PILOT_EGRESS)
        self.publisher = asyncio.Lock()
        self.live_transport = False
        self.rehearsal_used = False
        self.terminal = False
        self.viewers = asyncio.Semaphore(2)

    async def __call__(self, scope, receive, send):
        if scope["type"] == "websocket":
            await self.ingest(scope,receive,send)
        elif scope["type"] == "http":
            await self.http(scope,send)
        elif scope["type"] == "lifespan":
            while True:
                event=await receive()
                if event["type"]=="lifespan.startup":
                    await send({"type":"lifespan.startup.complete"})
                elif event["type"]=="lifespan.shutdown":
                    await send({"type":"lifespan.shutdown.complete"})
                    return

    @staticmethod
    async def reply(send, status, data=b"", content_type=b"text/plain", extra=()):
        await send({"type":"http.response.start","status":status,"headers":[
            (b"content-type",content_type),(b"content-length",str(len(data)).encode()),
            (b"cache-control",b"private, no-store"),(b"x-content-type-options",b"nosniff"),*extra]})
        await send({"type":"http.response.body","body":data})
    async def http(self,scope,send):
        if scope.get("method")!="GET":
            return await self.reply(send,405)
        if scope.get("query_string"):
            return await self.reply(send,400)
        path=scope.get("path","")
        if path in ("/health","/ready"):
            ok=await asyncio.to_thread(self.health)
            body=json.dumps({"status":"terminal" if self.terminal else ("ready" if ok else "unavailable"),"transport":"wss+rtmp-loopback",
                             "recording":False,"mode":"private-rehearsal" if self.rehearsal else "guarded-pilot"}).encode()
            return await self.reply(send,200 if ok else 503,body,b"application/json")
        if not path.startswith("/hls/"+self.room+"/"):
            return await self.reply(send,404)
        if self.egress.remaining <= 0:
            return await self.reply(send,429)
        if bearer(scope) is None:
            return await self.reply(send,401)
        if self.terminal or not self.live_transport:
            return await self.reply(send,403)
        # Fail fast instead of accumulating unbounded protected HLS requests.
        if self.viewers.locked():
            return await self.reply(send,429)
        async with self.viewers:
            req=headers(scope)
            response={}
            def start(status,hdr): response.update(code=int(status.split()[0]),headers=hdr)
            env={"REQUEST_METHOD":"GET","PATH_INFO":path,"QUERY_STRING":"",
                 "HTTP_AUTHORIZATION":req.get(b"authorization",""),"HTTP_RANGE":req.get(b"range","")}
            try:
                data=await asyncio.to_thread(lambda:b"".join(self.hls(env,start)))
            except Exception:
                return await self.reply(send,503)
            if response["code"]==200:
                if self.terminal or not self.live_transport:
                    return await self.reply(send,403)
                if not self.egress.reserve(len(data)):
                    return await self.reply(send,429)
            mime=next((v.encode() for k,v in response["headers"] if k.lower()=="content-type"),b"application/octet-stream")
            return await self.reply(send,response["code"],data,mime)

    async def ingest(self,scope,receive,send):
        event=await receive()
        if event["type"]!="websocket.connect":
            return
        if (scope.get("path")!="/ingest/"+self.room or scope.get("query_string") or
                self.terminal or self.publisher.locked() or self.ingress.remaining <= 0 or self.egress.remaining <= 0 or (self.rehearsal and self.rehearsal_used)):
            return await send({"type":"websocket.close","code":1008})
        token=bearer(scope)
        if token is None:
            return await send({"type":"websocket.close","code":1008})
        # Reserve the one publisher slot before an external auth round trip.
        async with self.publisher:
            expiry=await asyncio.to_thread(self.guard.verify,token)
            if self.terminal or expiry is None or expiry<=self.clock():
                return await send({"type":"websocket.close","code":1008})
            reader=writer=None
            tasks=[]
            accepted=False
            try:
                # Fixed trusted loopback, never a client-supplied destination.
                reader,writer=await asyncio.wait_for(self.connect("127.0.0.1",1935),timeout=3)
                if self.terminal:
                    return
                await send({"type":"websocket.accept"}); accepted=True
                if self.terminal:
                    return
                self.live_transport=True
                if self.rehearsal: self.rehearsal_used=True
                async def from_client():
                    while True:
                        msg=await asyncio.wait_for(receive(),timeout=20)
                        if msg["type"]=="websocket.disconnect": return
                        data=msg.get("bytes")
                        if (msg["type"]!="websocket.receive" or not isinstance(data,bytes) or
                                not 1<=len(data)<=MAX_MESSAGE or not self.ingress.reserve(len(data))):
                            return
                        writer.write(data)
                        await asyncio.wait_for(writer.drain(),timeout=5)
                async def to_client():
                    while True:
                        block=await reader.read(MAX_MESSAGE)
                        if not block or not self.egress.reserve(len(block)): return
                        await asyncio.wait_for(send({"type":"websocket.send","bytes":block}),timeout=5)
                async def lease():
                    while self.clock()<expiry:
                        await asyncio.sleep(min(10,max(0,(expiry-self.clock()).total_seconds())))
                        if self.clock()>=expiry or await asyncio.to_thread(self.guard.verify,token) is None:
                            return
                tasks=[asyncio.create_task(fn()) for fn in (from_client,to_client,lease)]
                await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED,
                    timeout=min(MAX_LEASE_SECONDS,max(0,(expiry-self.clock()).total_seconds())))
            except (OSError,asyncio.TimeoutError,RuntimeError):
                pass
            finally:
                self.live_transport=False
                for task in tasks: task.cancel()
                if tasks: await asyncio.gather(*tasks,return_exceptions=True)
                if writer is not None:
                    writer.close()
                    with suppress(OSError,asyncio.TimeoutError): await asyncio.wait_for(writer.wait_closed(),timeout=2)
                with suppress(Exception):
                    await send({"type":"websocket.close","code":1000 if accepted else 1011})


def stop_media(process):
    """A successful stop confirms the process that owns its in-memory HLS buffers exited."""
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)
    return process.poll() is not None


def cleanup_tick(app, process, control_origin, edge_token, request=json_request, *, edge_id=None):
    """Fail closed before killing the media process; acknowledge only after confirmed exit."""
    url = control_origin + "/v1/live/control/rooms/" + app.room + "/cleanup"
    hdr = {"X-Mobster-Live-Edge-Token": edge_token}
    scope={"edgeId":room_id(edge_id)} if edge_id is not None else {}
    status, result = request(url, hdr, scope)
    if status != 200 or result.get("roomId") != app.room or result.get("cleanupRequired") is not True:
        return False
    app.terminal = True
    app.live_transport = False
    if not stop_media(process):
        return False
    status, result = request(url, hdr, {**scope,"acknowledge": True})
    return status == 200 and result.get("roomId") == app.room and result.get("acknowledged") is True


def main():
    import uvicorn
    mode=os.environ.get("MOBSTER_LIVE_WSS_MODE","")
    if mode=="rotating":
        from .live_rotating_edge import run
        return run()
    if mode not in {"rehearsal","guarded"}:
        raise SystemExit("explicit live WSS mode required")
    room=room_id(os.environ.get("MOBSTER_LIVE_ROOM_ID",""))
    preview=secret("MOBSTER_LIVE_PREVIEW_PASSWORD")
    observer=secret("MOBSTER_LIVE_OBSERVER_PASSWORD")
    callback=secret("MOBSTER_LIVE_AUTH_CALLBACK_SECRET")
    cdn=secret("MOBSTER_LIVE_HLS_CDN_SECRET")
    edge_token=secret("MOBSTER_NATIVE_LIVE_EDGE_TOKEN")
    control=os.environ.get("MOBSTER_LIVE_CONTROL_ORIGIN","")
    test=None
    if mode=="rehearsal":
        pub=secret("MOBSTER_LIVE_REHEARSAL_PUBLISH_GRANT")
        view=secret("MOBSTER_LIVE_REHEARSAL_VIEW_GRANT")
        end=datetime.fromisoformat(os.environ["MOBSTER_LIVE_REHEARSAL_EXPIRES_AT"].replace("Z","+00:00"))
        if len({preview,observer,callback,cdn,edge_token,pub,view})!=7:
            raise SystemExit("all live secrets must be distinct")
        test=Rehearsal(room,pub,view,end)
    else:
        ingest=secret("MOBSTER_NATIVE_LIVE_INGEST_TOKEN")
        if len({preview,observer,callback,cdn,edge_token,ingest})!=6 or os.environ.get("MOBSTER_LIVE_PUBLISHER_GUARD_ENABLED")!="true":
            raise SystemExit("guarded live requires distinct credentials and explicit enablement")
    guard=PublisherGuard(room,control,edge_token,preview,observer,callback,
                          request=test.authorize if test else json_request)
    hls=LiveHlsEdge(room,control,edge_token,preview,authorize=test.authorize if test else json_request,
                    fetch=lambda r,n,_:upstream(r,n,cdn,trusted_cdn=True))
    cfg=guarded_config(room,preview,observer,callback,tls=False)
    # Official MediaMTX trusted-CDN mode avoids reader cookie/query redirects.
    # It is enabled solely on the protected loopback HLS listener.
    cfg["hlsCDNSecret"]=cdn
    # Only the WSS/HTTPS frontend (terminated by Render) may talk to this private
    # RTMP loopback. The original RTMPS-only local variant is unchanged.
    assert cfg["rtmpAddress"].startswith("127.0.0.1:") and cfg["hlsAddress"].startswith("127.0.0.1:")
    assert cfg["apiAddress"].startswith("127.0.0.1:") and cfg["paths"][room]["record"] is False
    assert cfg["hlsDirectory"] == "" and cfg["playback"] is False
    stop=threading.Event()
    server=make_server("127.0.0.1",8896,guard,handler_class=QuietHandler)
    auth_thread=threading.Thread(target=server.serve_forever,daemon=True)
    auth_thread.start()
    with tempfile.TemporaryDirectory(prefix="mobster-live-") as temp:
        path=temp+"/mediamtx.yml"
        fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
        with os.fdopen(fd,"w") as f: json.dump(cfg,f)
        # Disable media logs altogether: RTMP's private query may include credentials.
        process=subprocess.Popen([os.environ.get("MEDIAMTX_BIN","/usr/local/bin/mediamtx"),path],
                                 stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        local_auth={"Authorization":"Basic "+base64.b64encode(("observer:"+observer).encode()).decode()}
        def health():
            try:
                if app.terminal:
                    return process.poll() is not None and auth_thread.is_alive()
                return process.poll() is None and auth_thread.is_alive() and json_request(
                    "http://127.0.0.1:9997/v3/paths/list",local_auth)[0]==200
            except (OSError,ValueError): return False
        app=LiveWebsocketEdge(room,guard,hls,health,rehearsal=mode=="rehearsal")
        if mode=="guarded":
            worker=GuardedObserver(guard,ingest)
            def observe():
                while not stop.is_set():
                    try:
                        if cleanup_tick(app,process,guard.origin,edge_token):
                            return
                        if not app.terminal:
                            worker.tick()
                    except (OSError,ValueError,RuntimeError,TypeError,AttributeError,subprocess.TimeoutExpired):
                        worker.previous=None
                    stop.wait(10)
            threading.Thread(target=observe,daemon=True).start()
        try:
            uvicorn.run(app,host="0.0.0.0",port=int(os.environ.get("PORT","10000")),
                        access_log=False,log_level="warning",ws_max_size=MAX_MESSAGE,ws_max_queue=4,
                        limit_concurrency=20)
        finally:
            stop.set()
            stop_media(process)
            server.shutdown();server.server_close()


if __name__=="__main__":
    main()
