"""Build aligned VOD HLS packages in a private temporary directory.

Only callers holding verified local original bytes may invoke this module.
It does not publish, sign, or fetch any media.
"""
import hashlib
import json
import math
import re
import subprocess
from pathlib import Path

from .video_rendition import QUALITIES, MAX_SOURCE, MAX_DURATION, probe

SEGMENT_SECONDS = 4
FPS = 30
MAX_SEGMENTS = 31
MAX_PACKAGE_BYTES = 192 * 1024**2
MAX_PLAYLIST_BYTES = 8192
MAX_SEGMENT_BYTES = 8 * 1024**2
SEGMENT = re.compile(r"seg[0-9]{3}\.ts")


def _fingerprint(path, limit):
    size = path.stat().st_size
    if not path.is_file() or path.is_symlink() or not 0 < size <= limit:
        raise ValueError("invalid package object")
    sha = hashlib.sha256()
    with path.open("rb") as stream:
        for block in iter(lambda: stream.read(1024**2), b""):
            sha.update(block)
    return {"sizeBytes":size,"sha256":sha.hexdigest()}


def _first_video_packet(path):
    result = subprocess.run(["ffprobe","-v","error","-protocol_whitelist","file",
        "-select_streams","v:0","-show_entries","packet=flags,pts_time",
        "-read_intervals","%+#1","-of","json",str(path)],
        capture_output=True,timeout=10,check=True)
    if len(result.stdout)>32768:
        raise ValueError("packet probe too large")
    packets=json.loads(result.stdout).get("packets",[])
    if len(packets)!=1 or "K" not in packets[0].get("flags",""):
        raise ValueError("segment is not independently decodable")
    pts=float(packets[0]["pts_time"])
    if not math.isfinite(pts):
        raise ValueError("invalid segment timestamp")
    return pts


def validate_variant(folder, quality, original_duration, original_audio):
    """Accept only locally generated, finite, contiguous MPEG-TS playlists."""
    folder=Path(folder)
    playlist=folder/"index.m3u8"
    metadata=_fingerprint(playlist,MAX_PLAYLIST_BYTES)
    lines=playlist.read_text(encoding="ascii").splitlines()
    if not lines or lines[0]!="#EXTM3U" or lines[-1]!="#EXT-X-ENDLIST":
        raise ValueError("incomplete VOD playlist")
    allowed={"#EXTM3U","#EXT-X-VERSION:6","#EXT-X-VERSION:3",
             "#EXT-X-MEDIA-SEQUENCE:0",
             "#EXT-X-PLAYLIST-TYPE:VOD","#EXT-X-INDEPENDENT-SEGMENTS","#EXT-X-ENDLIST"}
    required={"#EXT-X-MEDIA-SEQUENCE:0","#EXT-X-PLAYLIST-TYPE:VOD","#EXT-X-INDEPENDENT-SEGMENTS"}
    target_lines=[line for line in lines if line.startswith("#EXT-X-TARGETDURATION:")]
    if len(target_lines)!=1 or not re.fullmatch(r"#EXT-X-TARGETDURATION:[1-4]",target_lines[0]):
        raise ValueError("invalid target duration")
    target=int(target_lines[0].split(":")[1])
    allowed.add(target_lines[0])
    if not required.issubset(lines):
        raise ValueError("missing VOD attributes")
    entries=[]
    pending=None
    width=height=None
    for line in lines:
        if line in allowed:
            if pending is not None:
                raise ValueError("missing segment URI")
            continue
        if line.startswith("#EXTINF:"):
            if pending is not None or not re.fullmatch(r"#EXTINF:[0-9]{1,2}(?:\.[0-9]{1,9})?,",line):
                raise ValueError("invalid segment duration")
            pending=float(line[8:-1])
            if not 0<pending<=SEGMENT_SECONDS+1/FPS:
                raise ValueError("segment duration exceeds bound")
            continue
        if (pending is None or not SEGMENT.fullmatch(line) or
                line!=f"seg{len(entries):03d}.ts" or len(entries)>=MAX_SEGMENTS):
            raise ValueError("invalid segment sequence")
        path=folder/line
        info=_fingerprint(path,MAX_SEGMENT_BYTES)
        w,h,_,codec,audio=probe(path)
        if min(w,h)!=quality or codec!="h264" or bool(audio)!=bool(original_audio) or (audio and audio!=["aac"]):
            raise ValueError("segment stream mismatch")
        if width is None:
            width,height=w,h
        if (w,h)!=(width,height):
            raise ValueError("inconsistent rendition dimensions")
        pts=_first_video_packet(path)
        entries.append({"name":line,"duration":pending,"pts":pts,**info})
        pending=None
    if pending is not None or not entries:
        raise ValueError("missing segments")
    if abs(sum(e["duration"] for e in entries)-original_duration)>.2:
        raise ValueError("incomplete video timeline")
    if any(math.floor(e["duration"]+.5)>target for e in entries):
        raise ValueError("invalid declared target duration")
    if any(abs(e["duration"]-SEGMENT_SECONDS)>1/FPS for e in entries[:-1]):
        raise ValueError("nonuniform segment boundaries")
    first_pts=entries[0]["pts"]
    for index,entry in enumerate(entries):
        if abs(entry["pts"]-first_pts-index*SEGMENT_SECONDS)>1/FPS:
            raise ValueError("segment timestamp discontinuity")
    expected={"index.m3u8",*(e["name"] for e in entries)}
    if {p.name for p in folder.iterdir()}!=expected:
        raise ValueError("unexpected package objects")
    # Advertise measured muxed peak bitrate, not the encoder target alone.
    bandwidth=max(math.ceil(e["sizeBytes"]*8/e["duration"]) for e in entries)
    return {"quality":quality,"width":width,"height":height,"bandwidth":bandwidth,
            "playlist":metadata,"segments":entries}


def _encode_variant(source, folder, quality):
    rate=QUALITIES[quality]
    scale=f"scale=trunc(iw*{quality}/min(iw\\,ih)/2)*2:trunc(ih*{quality}/min(iw\\,ih)/2)*2,setsar=1,fps={FPS}"
    subprocess.run(["ffmpeg","-nostdin","-v","error","-y","-protocol_whitelist","file",
        "-max_alloc","67108864","-threads","1","-i",str(source),
        "-map","0:V:0","-map","0:a:0?","-map_metadata","-1","-map_chapters","-1",
        "-sn","-dn","-t",str(MAX_DURATION+0.2),"-vf",scale,"-filter_threads","1","-c:v","libx264","-pix_fmt","yuv420p",
        "-preset","veryfast","-threads","2","-b:v",str(rate),"-maxrate",str(rate),
        "-bufsize",str(rate*2),"-g",str(FPS*SEGMENT_SECONDS),"-keyint_min",str(FPS*SEGMENT_SECONDS),
        "-sc_threshold","0","-bf","0","-force_key_frames","expr:gte(t,n_forced*4)",
        "-c:a","aac","-b:a","96000","-ac","2","-ar","48000",
        "-f","hls","-hls_time","4","-hls_playlist_type","vod",
        "-hls_flags","independent_segments","-hls_segment_filename","seg%03d.ts","index.m3u8"],
        cwd=folder,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,
        timeout=240,check=True)


def build_package(source, destination, tiers=None):
    """Return a validated package inventory or None for unsupported originals.

    Destination must not exist. Caller owns its private temp directory and must
    remove partial output on failure. Nothing is usable until this returns.
    """
    source=Path(source).resolve(strict=True)
    destination=Path(destination).resolve()
    if not source.is_file() or not 0<source.stat().st_size<=MAX_SOURCE:
        return None
    w,h,duration,_,audio=probe(source)
    if duration>MAX_DURATION or max(w,h)/min(w,h)>3:
        return None
    candidates=sorted({q for q in (QUALITIES if tiers is None else tiers)
                       if type(q) is int and q in QUALITIES and q<=min(w,h)})
    if len(candidates)<2:
        return None
    destination.mkdir(mode=0o700)
    variants=[]
    total=0
    for quality in candidates:
        folder=destination/str(quality)
        folder.mkdir(mode=0o700)
        _encode_variant(source,folder,quality)
        variant=validate_variant(folder,quality,duration,audio)
        if variant["width"]>w or variant["height"]>h:
            raise ValueError("rendition upscaled original")
        if variants:
            a,b=variants[0]["segments"],variant["segments"]
            if len(a)!=len(b) or any(abs(x["duration"]-y["duration"])>1/FPS or
                                    abs(x["pts"]-y["pts"])>1/FPS for x,y in zip(a,b)):
                raise ValueError("rendition timelines do not align")
        total+=variant["playlist"]["sizeBytes"]+sum(e["sizeBytes"] for e in variant["segments"])
        if total>MAX_PACKAGE_BYTES:
            raise ValueError("package exceeds scratch budget")
        variants.append(variant)
    lines=["#EXTM3U","#EXT-X-VERSION:6","#EXT-X-INDEPENDENT-SEGMENTS"]
    for v in variants:
        lines.extend([f'#EXT-X-STREAM-INF:BANDWIDTH={v["bandwidth"]},RESOLUTION={v["width"]}x{v["height"]},FRAME-RATE={FPS:.3f}',
                      f'{v["quality"]}/index.m3u8'])
    master=destination/"master.m3u8"
    master.write_text("\n".join(lines)+"\n",encoding="ascii")
    info=_fingerprint(master,MAX_PLAYLIST_BYTES)
    if total+info["sizeBytes"]>MAX_PACKAGE_BYTES:
        raise ValueError("package exceeds scratch budget")
    return {"master":info,"variants":variants,"totalBytes":total+info["sizeBytes"]}
