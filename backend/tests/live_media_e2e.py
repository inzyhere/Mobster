"""Bounded loopback-only synthetic media exercise; explicit operator invocation.

Uses the real pinned MediaMTX, Uvicorn, TLS WebSockets, guard/observer, FFmpeg,
HLS edge and cleanup_tick. CI requires actual WSGI/SQL control routes on an
explicit disposable local DB; local smoke mode uses an isolated in-memory fixture.
No production origin, credentials, disk media, music, customer data, or spend.
"""
import asyncio
import base64
from contextlib import suppress, contextmanager
from unittest.mock import patch
from datetime import datetime, timedelta, timezone
import json
import io
import hashlib
import os
from pathlib import Path
import re
import secrets
import ssl
import subprocess
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.request import Request, build_opener, ProxyHandler, HTTPSHandler
import uuid
from wsgiref.simple_server import make_server

import uvicorn
from websockets.asyncio.client import connect
from websockets.exceptions import InvalidStatus
from backend.mobster.live_media_pilot import json_request
from backend.mobster.live_publisher_guard import PublisherGuard, GuardedObserver, QuietHandler, guarded_config
from backend.mobster.live_hls_edge import LiveHlsEdge, upstream
from backend.mobster.live_websocket_edge import LiveWebsocketEdge, cleanup_tick, stop_media, MAX_MESSAGE
from backend.mobster.live_rotating_edge import RoomRuntime, RotatingEdge

ORIGIN = "https://synthetic.invalid"
LIMIT_SECONDS = 100
def now():
    return datetime.now(timezone.utc)

def token():
    return secrets.token_urlsafe(32)

class SyntheticControl:
    """Strict control fixture. Never contacts real account/API/storage."""
    def __init__(self, room, edge, pub, viewer, ingest):
        self.room, self.edge, self.pub, self.viewer, self.ingest = room,edge,pub,viewer,ingest
        self.started = self.ended = self.acknowledged = False
        self.expiry = now() + timedelta(seconds=LIMIT_SECONDS)
        self.process = None
        self.lock = threading.Lock()
    def admit_viewer(self):
        return self.viewer
    def finish(self):
        self.ended=True
    def verify_terminal(self):
        assert self.acknowledged
    def request(self, url, headers, payload=None):
        if url.startswith("http://127.0.0.1:9997/"):
            return json_request(url, headers, payload)
        prefix = ORIGIN + "/v1/live/control/rooms/" + self.room
        if not url.startswith(prefix):
            raise AssertionError("nonlocal origin forbidden")
        operation = url[len(prefix):]
        with self.lock:
            if operation == "/events":
                if headers != {"X-Mobster-Ingest-Token":self.ingest}:
                    return 401,{}
                if self.ended:
                    return 409,{"code":"live_room_conflict"}
                if payload["action"] in ("start","heartbeat"):
                    self.started=True
                elif payload["action"]=="end":
                    self.ended=True
                return 200,{"roomId":self.room,"roomState":"ended" if self.ended else "broadcasting"}
            if headers != {"X-Mobster-Live-Edge-Token":self.edge}:
                return 401,{}
            if operation=="/cleanup":
                if payload=={"acknowledge":True}:
                    if not self.ended or self.process.poll() is None:
                        return 409,{}
                    self.acknowledged=True
                elif payload!={}:
                    return 400,{}
                return 200,{"roomId":self.room,"cleanupRequired":self.ended,"acknowledged":self.acknowledged}
            purpose=payload.get("purpose")
            expected=self.pub if purpose=="publish" else self.viewer if purpose=="view" and self.started else None
            if (operation!="/authorize/"+str(purpose) or not expected or payload.get("grant")!=expected
                    or self.ended or now()>=self.expiry):
                return 403,{}
            return 200,{"allowed":True,"roomId":self.room,"purpose":purpose,"expiresAt":self.expiry.isoformat()}

class SyntheticRotationControl:
    """Local media-only fixture, never used by mandatory real database CI."""
    def __init__(self,edge,ingest):
        self.edge,self.ingest=edge,ingest
        self.room=self.edge_id=None
        self.ready=False
        self.count=0
        self.child=None
    def new_room(self,room):
        assert self.room==room and self.ready and self.child is None
        self.child=SyntheticControl(room,self.edge,token(),token(),self.ingest)
        self.count+=1
    def __getattr__(self,name):
        return getattr(self.child,name)
    def request(self,url,headers,payload=None):
        # Local MediaMTX API is the only allowed transport besides fixture routes.
        if url.startswith("http://127.0.0.1:9997/"):
            return json_request(url,headers,payload)
        if url==ORIGIN+"/v1/live/control/slot":
            if headers!={"X-Mobster-Live-Edge-Token":self.edge}:return 401,{}
            if self.edge_id and payload["edgeId"]!=self.edge_id:return 409,{}
            self.edge_id=payload["edgeId"]
            if self.room is None or (self.child is not None and self.child.acknowledged):
                self.child=None
                self.room=str(uuid.uuid4()) if self.count<2 else None
                self.ready=False
            if "readyRoomId" in payload:
                assert payload["readyRoomId"]==self.room
                self.ready=True
            return 200,{"roomId":self.room,"state":"prepared" if self.room and not self.child else
                        "broadcasting" if self.child and self.child.started else "scheduled" if self.child else "idle",
                        "ready":self.ready}
        if self.child is None:
            return 404,{}
        if url.endswith("/cleanup"):
            if payload.get("edgeId")!=self.edge_id:return 403,{}
            payload={k:v for k,v in payload.items() if k!="edgeId"}
        return self.child.request(url,headers,payload)

class DatabaseControl:
    """Real WSGI routes/SQL on explicitly disposable local Unix-socket DB."""
    def __init__(self, app, db, room, owner, viewer_account, tokens, edge, ingest):
        self.app,self.db,self.room,self.owner,self.viewer_account,self.tokens=app,db,room,owner,viewer_account,tokens
        self.edge,self.ingest=edge,ingest
        self.started=self.ended=self.acknowledged=False
        self.process=None
        self.create={"mode":"ephemeral_camera","title":"Synthetic transport trial","rightsConfirmed":True}
        if room is not None:self.new_room(room)
    def new_room(self,room):
        self.room=room
        self.started=self.ended=self.acknowledged=False
        assert self.call("/live/rooms",self.create,actor=self.owner)[0]==200
        status,result=self.call("/live/rooms/"+room+"/grants/publish/issue",{"mode":"native_camera"},actor=self.owner)
        assert status==200,status
        self.pub=result["grant"]
    def call(self,path,payload,*,actor=None,headers=None):
        raw=json.dumps(payload).encode()
        env={"PATH_INFO":path,"REQUEST_METHOD":"POST","QUERY_STRING":"","CONTENT_TYPE":"application/json",
             "CONTENT_LENGTH":str(len(raw)),"wsgi.input":io.BytesIO(raw)}
        for key,value in (headers or {}).items():
            env["HTTP_"+key.upper().replace("-","_")]=value
        if actor:env["HTTP_AUTHORIZATION"]="Bearer "+self.tokens[actor]
        status=[]
        body=b"".join(self.app(env,lambda s,h:status.append(int(s[:3]))))
        return status[0],json.loads(body)
    def request(self,url,headers,payload=None):
        if url.startswith("http://127.0.0.1:9997/"):
            return json_request(url,headers,payload)
        if url==ORIGIN+"/v1/live/control/slot":
            return self.call("/live/control/slot",payload,headers=headers)
        prefix=ORIGIN+"/v1/live/control/rooms/"+str(self.room)
        if not url.startswith(prefix):raise AssertionError("nonlocal origin forbidden")
        status,result=self.call(url[len(ORIGIN+"/v1"):],payload,headers=headers)
        if url.endswith("/events") and status==200:
            self.started=result.get("roomState")=="broadcasting"
        if url.endswith("/cleanup") and status==200 and result.get("acknowledged") is True:
            self.acknowledged=True
        return status,result
    def admit_viewer(self):
        status,result=self.call("/live/rooms/"+self.room+"/grants/view/issue",{},actor=self.viewer_account)
        assert status==200,status
        # Owner is a different account; one viewer must consume the entire cap.
        assert self.call("/live/rooms/"+self.room+"/grants/view/issue",{},actor=self.owner)[0]==409
        return result["grant"]
    def finish(self):
        assert self.call("/live/rooms/"+self.room+"/finish",{},actor=self.owner)[0]==200
        self.ended=True
    def verify_terminal(self):
        with self.db() as con:
            row=con.execute("SELECT acknowledged_at FROM mobster_live_edge_cleanup WHERE room_id=%s",(self.room,)).fetchone()
            assert row and row[0] is not None
            assert con.execute("SELECT count(*) FROM native_live_grant WHERE room_id=%s",(self.room,)).fetchone()[0]==0
        # Pinned room tombstone forbids automatic reuse.
        assert self.call("/live/rooms",self.create,actor=self.owner)[0]==409
        assert self.call("/live/control/rooms/"+self.room+"/cleanup",{},headers={"X-Mobster-Live-Edge-Token":token()})[0]==401
        assert self.acknowledged

@contextmanager
def control_fixture(room,edge,pub,viewer,ingest,*,rotating=False):
    dsn=os.environ.get("MOBSTER_EPHEMERAL_TEST_DATABASE_URL")
    if not dsn:
        if os.environ.get("MOBSTER_SYNTHETIC_REAL_DB_REQUIRED")=="true":
            raise AssertionError("disposable PostgreSQL required")
        yield SyntheticRotationControl(edge,ingest) if rotating else SyntheticControl(room,edge,pub,viewer,ingest)
        return
    import psycopg
    from psycopg.conninfo import conninfo_to_dict
    from backend.mobster.http_api import FeedHttpApi
    from backend.mobster.migrations import apply_migrations
    config=conninfo_to_dict(dsn)
    if (not config.get("dbname","").startswith("ephemeral_")
            or not config.get("host","").startswith("/") or "," in config["host"]
            or not Path(config["host"]).is_dir() or config.get("hostaddr") or config.get("service")
            or dsn in {os.environ.get("DATABASE_URL"),os.environ.get("MOBSTER_DATABASE_URL")}):
        raise AssertionError("only explicit disposable local PostgreSQL Unix socket is allowed")
    from backend.tests.live_activation_fixture import runtime_login
    schema="synthetic_live_"+uuid.uuid4().hex
    with psycopg.connect(dsn) as con:con.execute("CREATE SCHEMA "+schema)
    def admin():
        return psycopg.connect(dsn,options="-c search_path="+schema+",public")
    drop_role=None
    try:
        owner,viewer_account=(str(uuid.uuid4()) for _ in range(2))
        tokens={owner:token(),viewer_account:token()}
        with admin() as con:
            apply_migrations(con)
            con.execute("UPDATE mobster_feature_activation SET enabled=true,change_ref='disposable-media-ci' WHERE feature='live'")
        db,drop_role=runtime_login(dsn,schema,admin)
        with db() as con:
            for account,key in tokens.items():
                con.execute("INSERT INTO fluxhub_account(account_id,username) VALUES (%s,%s)",(account,"trial_"+account[:8]))
                con.execute("""INSERT INTO fluxhub_auth_session(session_id,account_id,access_token_sha256,
                    access_expires_at) VALUES(%s,%s,%s,now()+interval '1 hour')""",
                    (str(uuid.uuid4()),account,hashlib.sha256(key.encode()).digest()))
        flags={name:"true" for name in (
            "MOBSTER_NATIVE_EPHEMERAL_LIVE_ENABLED","MOBSTER_NATIVE_LIVE_ENABLED","MOBSTER_NATIVE_LIVE_CONTROL_ENABLED",
            "MOBSTER_NATIVE_LIVE_GRANTS_ENABLED","MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED","MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED",
            "MOBSTER_LIVE_PUBLISHER_GUARD_ENABLED","MOBSTER_LIVE_PUBLISHER_TLS_ENABLED","MOBSTER_LIVE_HLS_EDGE_ENABLED",
            "MOBSTER_NATIVE_LIVE_OWNER_PILOT_ONLY","MOBSTER_NATIVE_LIVE_PILOT_PUBLIC_VIEWERS","MOBSTER_NATIVE_EPHEMERAL_CAPACITY_VERIFIED")}
        flags.update(MOBSTER_NATIVE_EPHEMERAL_MAX_VIEWERS="1",MOBSTER_NATIVE_EPHEMERAL_OWNER_ID=owner,
            MOBSTER_NATIVE_CAMERA_ROOM_ID=room or "",MOBSTER_LIVE_ROOM_ID=room or "",MOBSTER_NATIVE_LIVE_HLS_ROOM_ID=room or "",
            MOBSTER_NATIVE_LIVE_EDGE_TOKEN=edge,MOBSTER_NATIVE_LIVE_INGEST_TOKEN=ingest)
        if rotating:
            flags.update(MOBSTER_NATIVE_CAMERA_WSS_ENABLED="true",MOBSTER_NATIVE_LIVE_ROTATION_ENABLED="true",MOBSTER_NATIVE_LIVE_ROTATION_MAX_SESSIONS_PER_MONTH="2",
                         MOBSTER_NATIVE_LIVE_ROTATION_MONTHLY_BUDGET_BYTES=str(2*416*1024*1024))
        app=FeedHttpApi(db,b"x"*32,lambda key:next((a for a,t in tokens.items() if key==t),None))
        with patch.dict(os.environ,flags):
            yield DatabaseControl(app,db,room,owner,viewer_account,tokens,edge,ingest)
    finally:
        with psycopg.connect(dsn) as con:con.execute("DROP SCHEMA "+schema+" CASCADE")
        if drop_role:drop_role()

async def bounded_communicate(process,data):
    try:
        return await asyncio.wait_for(process.communicate(data),timeout=20)
    except (asyncio.TimeoutError,asyncio.CancelledError):
        if process.returncode is None:
            process.kill()
            await process.wait()
        raise

async def wait_until(fn, seconds=20):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if await asyncio.to_thread(fn):
            return
        await asyncio.sleep(.25)
    raise AssertionError("bounded readiness timeout")

def measure(pid):
    root=Path("/proc")/str(pid)
    status=(root/"status").read_text()
    stat=(root/"stat").read_text().rsplit(")",1)[1].split()
    return {"rssKiB":int(re.search(r"VmRSS:\s+(\d+)",status).group(1)),
            "cpuSeconds":(int(stat[11])+int(stat[12]))/os.sysconf("SC_CLK_TCK")}

async def trial(mediamtx, root, room):
    preview,observer,callback,cdn,edge,pub,viewer,ingest=(token() for _ in range(8))
    with control_fixture(room,edge,pub,viewer,ingest) as control:
        await run_trial(mediamtx,root,room,preview,observer,callback,cdn,edge,control.pub,viewer,ingest,control)

async def run_trial(mediamtx,root,room,preview,observer,callback,cdn,edge,pub,viewer,ingest,control,supervisor=None):
    if supervisor is not None:
        runtime=supervisor.runtime
        assert runtime and runtime.room==room
        guard,process,app,health=runtime.guard,runtime.process,runtime.app,runtime.health
        control.process=process
        if isinstance(control,SyntheticRotationControl):control.child.process=process
        asgi=supervisor
    else:
        guard=PublisherGuard(room,ORIGIN,edge,preview,observer,callback,request=control.request)
        hls=LiveHlsEdge(room,ORIGIN,edge,preview,authorize=control.request,
                        fetch=lambda r,n,_:upstream(r,n,cdn,trusted_cdn=True))
        cfg=guarded_config(room,preview,observer,callback,tls=False)
        cfg["hlsCDNSecret"]=cdn
        assert cfg["paths"][room]["record"] is False and cfg["playback"] is False and cfg["hlsDirectory"]==""
        config=root/"mediamtx.yml"
        config.write_text(json.dumps(cfg)); config.chmod(0o600)
        auth=make_server("127.0.0.1",8896,guard,handler_class=QuietHandler)
        thread=threading.Thread(target=auth.serve_forever,daemon=True);thread.start()
        process=subprocess.Popen([mediamtx,str(config)],cwd=root,stdin=subprocess.DEVNULL,
                                 stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        control.process=process
        auth_headers={"Authorization":"Basic "+base64.b64encode(("observer:"+observer).encode()).decode()}
        def health():
            try: return process.poll() is None and json_request("http://127.0.0.1:9997/v3/paths/list",auth_headers)[0]==200
            except (OSError,ValueError): return False
        app=LiveWebsocketEdge(room,guard,hls,health)
        asgi=app
    tls_cert,tls_key=root/"cert.pem",root/"key.pem"
    subprocess.run(["openssl","req","-x509","-newkey","rsa:2048","-nodes","-days","1","-subj","/CN=localhost",
                    "-addext","subjectAltName=DNS:localhost,IP:127.0.0.1","-keyout",str(tls_key),"-out",str(tls_cert)],
                   check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=10)
    tls=ssl.create_default_context(cafile=str(tls_cert))
    opener=build_opener(ProxyHandler({}),HTTPSHandler(context=tls))
    server=uvicorn.Server(uvicorn.Config(asgi,host="127.0.0.1",port=18080,access_log=False,log_level="warning",
              ssl_certfile=str(tls_cert),ssl_keyfile=str(tls_key),ws_max_size=MAX_MESSAGE,ws_max_queue=4,limit_concurrency=20))
    server_task=asyncio.create_task(server.serve())
    async def ws(grant):
        return await connect("wss://127.0.0.1:18080/ingest/"+room,
                             additional_headers={"Authorization":"Bearer "+grant},ssl=tls,proxy=None,max_size=MAX_MESSAGE,open_timeout=5)
    def get(name, grant=None):
        hdr={"Authorization":"Bearer "+grant} if grant else {}
        try:
            with opener.open(Request("https://127.0.0.1:18080/hls/"+room+"/"+name,headers=hdr),timeout=6) as response:
                return response.status,response.read(10*1024*1024+1)
        except HTTPError as exc:
            return exc.code,b""
    bridge_task=None
    ff=None
    tcp=None
    async def bridge(reader,writer):
        nonlocal bridge_task
        bridge_task=asyncio.current_task()
        async with await ws(pub) as remote:
            async def upload():
                while block:=await reader.read(MAX_MESSAGE):
                    await remote.send(block)
            async def download():
                async for block in remote:
                    writer.write(block); await writer.drain()
            tasks=[asyncio.create_task(upload()),asyncio.create_task(download())]
            try:
                await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
            finally:
                for task in tasks:task.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
                writer.close()
                with suppress(Exception): await writer.wait_closed()
    try:
        await wait_until(health)
        await wait_until(lambda:server.started)
        try:
            async with await ws(token()): pass
            raise AssertionError("unauthorized publisher accepted")
        except InvalidStatus as exc:
            assert exc.response.status_code==403,exc.response.status_code
        assert (await asyncio.to_thread(get,"index.m3u8"))[0]==401
        tcp=await asyncio.start_server(bridge,"127.0.0.1",0)
        port=tcp.sockets[0].getsockname()[1]
        # Generated moving pattern and silence only; real-time and bounded.
        ff=await asyncio.create_subprocess_exec("ffmpeg","-nostdin","-v","error","-re","-f","lavfi","-i",
            "testsrc2=size=320x180:rate=15","-f","lavfi","-i","anullsrc=channel_layout=mono:sample_rate=44100",
            "-t","60","-c:v","libx264","-threads","1","-preset","ultrafast","-g","30","-b:v","350k",
            "-maxrate","450k","-bufsize","600k","-c:a","aac","-b:a","32k","-f","flv",
            f"rtmp://127.0.0.1:{port}/{room}?user=publisher&pass={pub}",
            stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL)
        worker=GuardedObserver(guard,ingest)
        observe=supervisor.tick if supervisor is not None else worker.tick
        await asyncio.sleep(2)
        for _ in range(8):
            await asyncio.to_thread(observe)
            if control.started: break
            await asyncio.sleep(1.5)
        assert control.started,"actual progressing RTMP publisher never observed"
        print("RTMP source observed and authenticated",flush=True)
        viewer=control.admit_viewer()
        assert (await asyncio.to_thread(get,"index.m3u8",token()))[0]==403
        # Fetch real protected HLS playlist, map and segment; no generated
        # fragment is written to disk. FFmpeg decodes the received fMP4.
        for _ in range(6):
            status,playlist=await asyncio.to_thread(get,"index.m3u8",viewer)
            if status==200:break
            await asyncio.to_thread(observe)
            await asyncio.sleep(1)
        assert status==200,(status,"master playlist")
        lines=playlist.decode().splitlines()
        names=[line for line in lines if line and not line.startswith("#") and line.endswith(".m3u8")]
        names.extend(re.search(r'URI="([^"]+)"',line).group(1) for line in lines
                     if line.startswith("#EXT-X-MEDIA") and 'URI="' in line)
        stream_types=set()
        media_bytes=0
        segment=None
        for name in dict.fromkeys(names or ["index.m3u8"]):
            for _ in range(4):
                status,media=await asyncio.to_thread(get,name,viewer)
                if status==200:break
                await asyncio.to_thread(observe)
                await asyncio.sleep(1)
            assert status==200,(status,"media playlist")
            lines=media.decode().splitlines()
            init=next(re.search(r'URI="([^"]+)"',line).group(1) for line in lines if line.startswith("#EXT-X-MAP"))
            segment=next(line for line in reversed(lines) if line and not line.startswith("#"))
            code,init_bytes=await asyncio.to_thread(get,init,viewer);assert code==200
            code,segment_bytes=await asyncio.to_thread(get,segment,viewer);assert code==200
            data=init_bytes+segment_bytes
            media_bytes+=len(data)
            probe=await asyncio.create_subprocess_exec("ffprobe","-v","error","-show_streams","-of","json","-i","pipe:0",
                        stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
            raw,errors=await bounded_communicate(probe,data)
            assert probe.returncode==0,"ffprobe could not inspect protected HLS fragment"
            stream_types.update(item["codec_type"] for item in json.loads(raw)["streams"])
            decode=await asyncio.create_subprocess_exec("ffmpeg","-v","error","-xerror","-threads","1","-filter_threads","1","-i","pipe:0","-map","0",
                        "-f","null","-",stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE)
            _,errors=await bounded_communicate(decode,data)
            assert decode.returncode==0,"protected HLS fragment failed decode: "+errors.decode()[:300]
        assert {"audio","video"}<=stream_types,stream_types
        stats=measure(process.pid)
        stats.update(ingressBytes=96*1024*1024-app.ingress.remaining,egressBytes=256*1024*1024-app.egress.remaining)
        assert 1000<stats["ingressBytes"]<=96*1024*1024 and media_bytes<=stats["egressBytes"]<=256*1024*1024
        control.finish()
        if supervisor is not None:
            assert {p.name for p in Path(runtime.temp.name).iterdir()}=={"mediamtx.yml"},"unexpected persistent media"
            assert await asyncio.to_thread(supervisor.tick)=="cleaned"
            assert supervisor.runtime is None and not Path(runtime.temp.name).exists()
        else:
            assert await asyncio.to_thread(cleanup_tick,app,process,ORIGIN,edge,control.request)
        assert control.acknowledged and process.poll() is not None
        control.verify_terminal()
        assert (await asyncio.to_thread(get,segment,viewer))[0] in (403,404)
        try:
            async with await ws(pub): pass
            raise AssertionError("terminal room admitted publisher replay")
        except InvalidStatus as exc:
            assert exc.response.status_code==403
        expected_files={"key.pem","cert.pem"} if supervisor is not None else {"mediamtx.yml","key.pem","cert.pem"}
        assert {p.name for p in root.iterdir()}==expected_files,"unexpected persistent files"
        print(json.dumps({"decodedVideoAudio":True,"unauthorizedDenied":True,"terminalCleanup":True,
                          "replayDenied":True,"noMediaFiles":True,"resourceSample":stats,"controlFixture":"disposable-postgres-wsgi" if isinstance(control,DatabaseControl) else "synthetic"}),flush=True)
    finally:
        if tcp:tcp.close();await tcp.wait_closed()
        if ff and ff.returncode is None:
            ff.terminate()
            with suppress(asyncio.TimeoutError): await asyncio.wait_for(ff.wait(),timeout=3)
            if ff.returncode is None: ff.kill();await ff.wait()
        if bridge_task:
            bridge_task.cancel(); await asyncio.gather(bridge_task,return_exceptions=True)
        server.should_exit=True
        try:
            await asyncio.wait_for(server_task,timeout=10)
        finally:
            if supervisor is not None:
                if supervisor.runtime is runtime:supervisor.discard(runtime)
            else:
                stop_media(process)
                auth.shutdown();auth.server_close();thread.join(timeout=2)

async def rotating_trials(mediamtx):
    preview,observer,callback,cdn,edge,pub,viewer,ingest=(token() for _ in range(8))
    with control_fixture(None,edge,pub,viewer,ingest,rotating=True) as control:
        supervisor=RotatingEdge(ORIGIN,edge,
            lambda room:RoomRuntime(room,ORIGIN,edge,ingest,preview,observer,callback,cdn,request=control.request,mediamtx=mediamtx),
            request=control.request)
        rooms=[]
        try:
            for _ in range(2):
                assert await asyncio.to_thread(supervisor.tick)=="ready"
                room=supervisor.runtime.room
                assert room not in rooms
                rooms.append(room)
                control.new_room(room)
                with tempfile.TemporaryDirectory(prefix="mobster-rotating-live-") as tmp:
                    await asyncio.wait_for(run_trial(mediamtx,Path(tmp),room,preview,observer,callback,cdn,edge,
                        control.pub,viewer,ingest,control,supervisor),timeout=LIMIT_SECONDS)
            assert await asyncio.to_thread(supervisor.tick)=="idle"
            print("Automatic two-room rotation and monthly count ceiling passed.",flush=True)
        finally:
            if supervisor.runtime is not None:supervisor.discard(supervisor.runtime)

def main():
    mediamtx=os.environ.get("MOBSTER_SYNTHETIC_MEDIAMTX_BIN")
    if not mediamtx or not os.path.isabs(mediamtx):
        raise SystemExit("supply checksum-verified absolute MediaMTX 1.22.1 path")
    assert subprocess.check_output([mediamtx,"--version"],text=True,timeout=5).strip().lstrip("v")=="1.22.1"
    with tempfile.TemporaryDirectory(prefix="mobster-synthetic-live-") as tmp:
        # A terminal pinned room cannot be reused. A fresh UUID and process
        # prove the manual rotation path, not automatic provisioning.
        asyncio.run(asyncio.wait_for(trial(mediamtx,Path(tmp),str(uuid.uuid4())),timeout=LIMIT_SECONDS))
    with tempfile.TemporaryDirectory(prefix="mobster-synthetic-live-") as tmp:
        asyncio.run(asyncio.wait_for(trial(mediamtx,Path(tmp),str(uuid.uuid4())),timeout=LIMIT_SECONDS))
    print("Two isolated fixed-room rotations passed.",flush=True)
    asyncio.run(asyncio.wait_for(rotating_trials(mediamtx),timeout=2*LIMIT_SECONDS+30))

if __name__=="__main__":
    main()
