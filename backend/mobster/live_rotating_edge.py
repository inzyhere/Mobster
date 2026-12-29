"""One opt-in rotating MediaMTX child, automatic fresh UUID only after confirmed exit.

No direct public media server ports, persistent media, broad room creation,
or stale-worker takeover of an admitted room. The ASGI listener remains up
between rooms; all publisher/viewer traffic uses the existing guarded routes.
"""
import base64
import json
import os
from pathlib import Path
import subprocess
import tempfile
import threading
import time
import uuid
from wsgiref.simple_server import make_server

from .live_media_pilot import json_request, origin, room_id, secret
from .live_publisher_guard import PublisherGuard, GuardedObserver, QuietHandler, guarded_config
from .live_hls_edge import LiveHlsEdge, upstream
from .live_websocket_edge import LiveWebsocketEdge, cleanup_tick, stop_media, MAX_MESSAGE


class RoomRuntime:
    def __init__(self, room, control, edge, ingest, preview, observer, callback, cdn, *, request=json_request, mediamtx=None):
        self.room=room_id(room)
        self.slot_state="prepared"
        self.guard=PublisherGuard(room,control,edge,preview,observer,callback,request=request)
        self.hls=LiveHlsEdge(room,control,edge,preview,authorize=request,
                            fetch=lambda r,n,_:upstream(r,n,cdn,trusted_cdn=True))
        cfg=guarded_config(room,preview,observer,callback,tls=False)
        cfg["hlsCDNSecret"]=cdn
        assert cfg["hlsDirectory"]=="" and cfg["playback"] is False and cfg["paths"][room]["record"] is False
        self.worker=GuardedObserver(self.guard,ingest,ephemeral=True)
        self.temp=tempfile.TemporaryDirectory(prefix="mobster-live-slot-")
        self.auth=None
        self.process=None
        try:
            path=Path(self.temp.name)/"mediamtx.yml"
            fd=os.open(path,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600)
            with os.fdopen(fd,"w") as f:json.dump(cfg,f)
            self.auth=make_server("127.0.0.1",8896,self.guard,handler_class=QuietHandler)
            self.thread=threading.Thread(target=self.auth.serve_forever,daemon=True)
            self.thread.start()
            self.process=subprocess.Popen([mediamtx or os.environ.get("MEDIAMTX_BIN","/usr/local/bin/mediamtx"),str(path)],
                cwd=self.temp.name,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            self.local_auth={"Authorization":"Basic "+base64.b64encode(("observer:"+observer).encode()).decode()}
            self.app=LiveWebsocketEdge(room,self.guard,self.hls,self.health)
        except BaseException:
            self.close()
            raise

    def health(self):
        try:
            return (self.process is not None and self.process.poll() is None and self.thread.is_alive()
                    and json_request("http://127.0.0.1:9997/v3/paths/list",self.local_auth)[0]==200)
        except (OSError,ValueError):
            return False

    def close(self):
        if hasattr(self,"app"):
            self.app.terminal=True
            self.app.live_transport=False
        if self.process is not None:
            if not stop_media(self.process):
                raise RuntimeError("media process exit unconfirmed")
        if self.auth is not None:
            if hasattr(self,"thread") and self.thread.is_alive():
                self.auth.shutdown()
                self.thread.join(timeout=2)
            self.auth.server_close()
        self.temp.cleanup()

class RotatingEdge:
    def __init__(self,control,edge,runtime_factory,*,request=json_request,edge_id=None):
        self.origin=origin(control)
        self.edge=secret_value(edge)
        self.edge_id=room_id(edge_id or str(uuid.uuid4()))
        self.factory=runtime_factory
        self.request=request
        self.runtime=None
        self.stop=threading.Event()
        self.lock=threading.Lock()

    def slot(self,**extra):
        status,data=self.request(self.origin+"/v1/live/control/slot",
            {"X-Mobster-Live-Edge-Token":self.edge},{"edgeId":self.edge_id,**extra})
        if status!=200:
            raise RuntimeError("live slot unavailable")
        room=data.get("roomId")
        if room is not None: room_id(room)
        if data.get("state") not in ("idle","prepared","scheduled","broadcasting","ended","cancelled") or type(data.get("ready")) is not bool:
            raise ValueError("invalid slot response")
        return data

    def discard(self, runtime):
        runtime.close()
        with self.lock:
            if self.runtime is runtime:
                self.runtime=None

    def tick(self):
        runtime=self.runtime
        if runtime is not None:
            # Acknowledge only after confirmed child exit. Do not poll for a new
            # slot until ack is known; a lost acknowledgement response is retryable.
            if (runtime.slot_state!="prepared" or runtime.app.terminal) and cleanup_tick(runtime.app,runtime.process,self.origin,self.edge,self.request,edge_id=self.edge_id):
                self.discard(runtime)
                return "cleaned"
            if runtime.app.terminal:
                return "cleanup_pending"
            if not runtime.health():
                # Do not renew an unhealthy prepared slot or admit stale sockets.
                # Releasing a preallocated UUID is safe only when DB confirms no
                # room was ever created. Otherwise wait for room reaper/cleanup.
                runtime.app.live_transport=False
                if runtime.process.poll() is not None:
                    try:
                        self.slot(releasePreparedRoomId=runtime.room)
                    except (OSError,RuntimeError,ValueError):
                        return "media_failed"
                    self.discard(runtime)
                    return "released"
                return "media_unhealthy"
            state=self.slot()
            if state["roomId"]!=runtime.room:
                # Backend is authoritative. Never redirect old clients to a new room.
                self.discard(runtime)
                return "slot_changed"
            runtime.slot_state=state["state"]
            if not state["ready"] and state["state"] in ("prepared","scheduled","broadcasting"):
                self.slot(readyRoomId=runtime.room)
            return runtime.worker.tick()
        state=self.slot()
        room=state["roomId"]
        if room is None:
            return "idle"
        if state["state"]!="prepared":
            # Same worker can resume an unacknowledged cleanup but a fresh
            # worker never assumes a previous admitted process was safely exited.
            return "cleanup_unconfirmed"
        runtime=self.factory(room)
        with self.lock:
            self.runtime=runtime
        deadline=time.monotonic()+8
        while not runtime.health() and time.monotonic()<deadline:
            self.stop.wait(.2)
        if not runtime.health():
            self.discard(runtime)
            self.slot(releasePreparedRoomId=room)
            return "prepare_failed"
        self.slot(readyRoomId=room)
        return "ready"

    def supervise(self):
        while not self.stop.is_set():
            try:
                self.tick()
            except (OSError,ValueError,RuntimeError,TypeError,KeyError,AttributeError,subprocess.TimeoutExpired):
                # The DB freshness gate and per-request grants fail closed.
                # Never ack or rotate just because an upstream request failed.
                pass
            runtime=self.runtime
            self.stop.wait(10 if runtime is None or runtime.slot_state=="prepared" else 3)

    async def __call__(self,scope,receive,send):
        if scope["type"]=="lifespan":
            while True:
                event=await receive()
                if event["type"]=="lifespan.startup":
                    await send({"type":"lifespan.startup.complete"})
                elif event["type"]=="lifespan.shutdown":
                    await send({"type":"lifespan.shutdown.complete"})
                    return
        with self.lock:
            runtime=self.runtime
        if scope["type"]=="http" and scope.get("path") in ("/health","/ready") and scope.get("method")=="GET":
            # Keep the idle listener healthy; camera availability is determined
            # only by DB activation + prepared slot + fresh edge heartbeat.
            return await LiveWebsocketEdge.reply(send,200,b'{"status":"slot-supervisor","recording":false}',b"application/json")
        if runtime is not None:
            await runtime.app(scope,receive,send)
        elif scope["type"]=="websocket":
            await receive()
            await send({"type":"websocket.close","code":1008})
        elif scope["type"]=="http":
            await LiveWebsocketEdge.reply(send,404)

def secret_value(value):
    if not 32<=len(value)<=128 or not all(c.isascii() and (c.isalnum() or c in "-_") for c in value):
        raise ValueError("invalid live edge secret")
    return value

def run():
    import uvicorn
    if os.getenv("MOBSTER_LIVE_ROTATING_EDGE_ENABLED")!="true" or os.getenv("MOBSTER_LIVE_PUBLISHER_GUARD_ENABLED")!="true":
        raise SystemExit("rotating guarded edge must be explicitly enabled")
    control=origin(os.environ.get("MOBSTER_LIVE_CONTROL_ORIGIN",""))
    names=("MOBSTER_NATIVE_LIVE_EDGE_TOKEN","MOBSTER_NATIVE_LIVE_INGEST_TOKEN",
        "MOBSTER_LIVE_PREVIEW_PASSWORD","MOBSTER_LIVE_OBSERVER_PASSWORD",
        "MOBSTER_LIVE_AUTH_CALLBACK_SECRET","MOBSTER_LIVE_HLS_CDN_SECRET")
    edge,ingest,preview,observer,callback,cdn=values=tuple(secret(name) for name in names)
    if len(set(values))!=len(values):raise SystemExit("live credentials must differ")
    supervisor=RotatingEdge(control,edge,lambda room:RoomRuntime(room,control,edge,ingest,preview,observer,callback,cdn))
    thread=threading.Thread(target=supervisor.supervise,daemon=True)
    thread.start()
    try:
        uvicorn.run(supervisor,host="0.0.0.0",port=int(os.environ.get("PORT","10000")),access_log=False,
                    log_level="warning",ws_max_size=MAX_MESSAGE,ws_max_queue=4,limit_concurrency=20)
    finally:
        supervisor.stop.set()
        thread.join(timeout=20)
        if supervisor.runtime is not None:
            supervisor.discard(supervisor.runtime)
        # Mid-room shutdown intentionally does not claim backend cleanup.
        # A subsequent instance cannot take over an unacknowledged admitted slot.
