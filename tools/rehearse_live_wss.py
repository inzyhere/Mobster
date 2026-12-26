"""Private end-to-end transport probe: generated video and silent audio only.

Set MOBSTER_TEST_LIVE_ORIGIN, MOBSTER_LIVE_ROOM_ID and the two rehearsal
grants through the environment. No grant, private URL or captured media is
printed or persisted beyond a temporary synthetic fragment used by ffprobe.
"""
import asyncio
import json
import os
import re
import tempfile
from pathlib import Path
from urllib.parse import urlsplit

import httpx
import websockets


async def probe():
    origin=os.environ["MOBSTER_TEST_LIVE_ORIGIN"].rstrip("/")
    room=os.environ["MOBSTER_LIVE_ROOM_ID"]
    pub=os.environ["MOBSTER_LIVE_REHEARSAL_PUBLISH_GRANT"]
    view=os.environ["MOBSTER_LIVE_REHEARSAL_VIEW_GRANT"]
    parsed=urlsplit(origin)
    assert parsed.scheme=="https" or (parsed.scheme=="http" and parsed.hostname=="127.0.0.1")
    local=parsed.hostname=="127.0.0.1"
    ws=("wss" if parsed.scheme=="https" else "ws")+"://"+parsed.netloc+"/ingest/"+room
    hls=origin+"/hls/"+room+"/"
    view_headers={"Authorization":"Bearer "+view}
    connected=asyncio.Event()
    done=asyncio.Event()
    async def bridge(reader, writer):
        try:
            async with websockets.connect(ws,additional_headers={"Authorization":"Bearer "+pub},
                    max_size=65536,open_timeout=20,close_timeout=2,proxy=None if local else True) as transport:
                connected.set()
                async def send():
                    while data:=await reader.read(65536):
                        await transport.send(data)
                async def recv():
                    async for data in transport:
                        assert isinstance(data,bytes)
                        writer.write(data);await writer.drain()
                tasks=[asyncio.create_task(send()),asyncio.create_task(recv())]
                await asyncio.wait(tasks,return_when=asyncio.FIRST_COMPLETED)
                for t in tasks:t.cancel()
                await asyncio.gather(*tasks,return_exceptions=True)
        finally:
            writer.close()
            try:await writer.wait_closed()
            except OSError:pass
            done.set()
    async with httpx.AsyncClient(timeout=15,follow_redirects=False,trust_env=not local) as client:
        resp=await client.get(origin+"/ready")
        assert resp.status_code==200, f"health {resp.status_code}"
        assert resp.json()["recording"] is False
        assert (await client.get(hls+"index.m3u8")).status_code==401
        assert (await client.get(hls+"index.m3u8",headers=view_headers)).status_code==403
        try:
            async with websockets.connect(ws,open_timeout=10,proxy=None if local else True): pass
            raise AssertionError("unauthorized publish accepted")
        except websockets.exceptions.InvalidStatus as e:
            assert e.response.status_code==403
        server=await asyncio.start_server(bridge,"127.0.0.1",0)
        localport=server.sockets[0].getsockname()[1]
        proc=await asyncio.create_subprocess_exec("ffmpeg","-nostdin","-hide_banner","-loglevel","error",
            "-re","-f","lavfi","-i","testsrc2=size=320x240:rate=15",
            "-re","-f","lavfi","-i","anullsrc=r=32000:cl=mono",
            "-t","24","-threads","1","-c:v","libx264","-preset","ultrafast","-tune","zerolatency",
            "-pix_fmt","yuv420p","-g","30","-b:v","240k","-c:a","aac","-b:a","32k","-f","flv",
            f"rtmp://127.0.0.1:{localport}/{room}?user=publisher&pass={pub}",
            stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.PIPE)
        try:
            await asyncio.wait_for(connected.wait(),timeout=25)
            master=None
            for _ in range(12):
                response=await client.get(hls+"index.m3u8",headers=view_headers)
                if response.status_code==200 and "#EXTM3U" in response.text:
                    master=response.text;break
                if proc.returncode is not None:
                    _,err=await proc.communicate()
                    print("Synthetic encoder exited:",proc.returncode,
                          err.decode(errors="replace").replace(pub,"[redacted]").replace(view,"[redacted]")[-350:])
                    break
                print("Waiting for protected manifest:",response.status_code)
                await asyncio.sleep(.4)
            assert master is not None, "protected HLS master not ready"
            alternatives=[line for line in master.splitlines() if line and not line.startswith("#") and line.endswith(".m3u8")]
            audio=re.search(r'TYPE=AUDIO[^\n]*URI="([^"]+\.m3u8)"',master)
            assert alternatives and audio, "expected separate video and audio playlists"
            async def verify_variant(name, expected):
                response=await client.get(hls+name,headers=view_headers)
                assert response.status_code==200,response.status_code
                page=response.text
                init=re.search(r'URI="([^"]+\.mp4)"',page)
                segments=[line for line in page.splitlines() if line and not line.startswith("#")
                          and line.endswith((".m4s",".ts",".mp4"))]
                assert segments, "no media segments in authorized playlist"
                contents=b""
                if init:
                    init_response=await client.get(hls+init.group(1),headers=view_headers)
                    assert init_response.status_code==200,init_response.status_code
                    contents=init_response.content
                sample=await client.get(hls+segments[0],headers=view_headers)
                assert sample.status_code==200,sample.status_code
                assert len(sample.content)>100
                with tempfile.TemporaryDirectory() as d:
                    out=Path(d)/("generated.mp4" if init else "generated.ts")
                    out.write_bytes(contents+sample.content)
                    check=await asyncio.create_subprocess_exec("ffprobe","-v","error","-show_entries","stream=codec_name",
                        "-of","json",str(out),stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.PIPE)
                    stdout,_=await check.communicate()
                    assert check.returncode==0,"ffprobe could not decode synthetic segment"
                    names={x.get("codec_name") for x in json.loads(stdout)["streams"]}
                    assert expected in names,names
                    print("Protected synthetic HLS decoded:",",".join(sorted(names)))
            await verify_variant(alternatives[0],"h264")
            await verify_variant(audio.group(1),"aac")
            print("Authenticated publisher, protected manifest and decoded segment: PASS")
        finally:
            if proc.returncode is None:
                proc.terminate()
                await proc.communicate()
            server.close();await server.wait_closed()
        await asyncio.wait_for(done.wait(),timeout=12)
        assert (await client.get(hls+"index.m3u8",headers=view_headers)).status_code==403
        try:
            async with websockets.connect(ws,additional_headers={"Authorization":"Bearer "+pub},open_timeout=10,proxy=None if local else True): pass
            raise AssertionError("rehearsal room accepted replay publisher")
        except websockets.exceptions.InvalidStatus as e:
            assert e.response.status_code==403
        print("Unauthorized access and post-disconnect/replay refusal: PASS")


if __name__=="__main__": asyncio.run(probe())
