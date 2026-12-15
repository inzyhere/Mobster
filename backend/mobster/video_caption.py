"""Local multilingual transcription. No network inference or translation."""
import html
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import wave
from pathlib import Path

from .video_thumbnail import download_bounded, SOURCE_GATE

MAX_SOURCE = 128 * 1024**2
MAX_SECONDS = 600
MAX_TRACK_BYTES = 262144
MAX_JSON_BYTES = 2 * 1024**2


def timestamp(ms):
    hours, rest = divmod(ms,3600000)
    minutes, rest = divmod(rest,60000)
    seconds, millis = divmod(rest,1000)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{millis:03}"


def parse_transcript(doc, duration_ms):
    if (doc.get("model",{}).get("multilingual") is not True
            or doc.get("params",{}).get("translate") is not False):
        raise ValueError("original-language multilingual model required")
    language = doc.get("result",{}).get("language")
    if not isinstance(language,str) or not re.fullmatch(r"[a-z]{2,3}",language):
        raise ValueError("invalid detected language")
    segments = doc.get("transcription")
    if not isinstance(segments,list) or len(segments)>3000:
        raise ValueError("invalid transcription")
    cues = ["WEBVTT",""]
    previous = 0
    for segment in segments:
        offsets = segment["offsets"]
        start,end = offsets["from"],offsets["to"]
        if (type(start) is not int or type(end) is not int or
                not 0<=start<end<=duration_ms+1000):
            raise ValueError("invalid cue timing")
        text = segment["text"]
        if not isinstance(text,str) or len(text)>2000:
            raise ValueError("invalid cue text")
        # Treat model output as plain text, not VTT markup or cue separators.
        text = " ".join("".join(c for c in text if ord(c)>=32 or c.isspace()).split())
        if not text:
            continue
        start,end = max(start,previous),min(end,duration_ms)
        if end<=start:
            continue
        cues.extend([timestamp(start)+" --> "+timestamp(end),html.escape(text,quote=False),""])
        previous=end
    if len(cues)==2:
        return None,None
    vtt="\n".join(cues)+"\n"
    if len(vtt.encode("utf-8"))>MAX_TRACK_BYTES:
        raise ValueError("caption track too large")
    return language,vtt


def configured():
    executable = os.getenv("MOBSTER_WHISPER_BIN","whisper-cli")
    model = os.getenv("MOBSTER_WHISPER_MODEL","")
    if not model or not Path(model).is_file() or not shutil.which(executable) or not shutil.which("ffmpeg"):
        return None
    return executable,model


def transcribe(source, folder, runtime):
    audio=Path(folder)/"audio.wav"
    output=Path(folder)/"transcript"
    # Decode at most 601 seconds to distinguish an over-limit source from
    # a full short track. Never publish a truncated track as complete.
    run = subprocess.run(["ffmpeg","-nostdin","-v","error","-y","-protocol_whitelist","file",
        "-threads","1","-max_alloc","67108864","-i",str(source),"-map","0:a:0",
        "-vn","-sn","-dn","-ac","1","-ar","16000","-c:a","pcm_s16le",
        "-t",str(MAX_SECONDS+1),str(audio)], stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,timeout=120,check=False)
    if run.returncode!=0:
        raise ValueError("audio extraction unavailable")
    with wave.open(str(audio),"rb") as wav:
        duration_ms=wav.getnframes()*1000//wav.getframerate()
    if duration_ms>MAX_SECONDS*1000:
        return "unsupported",None,None
    if duration_ms==0:
        return "no_speech",None,None
    executable,model=runtime
    subprocess.run([executable,"-m",model,"-f",str(audio),"-l","auto",
        "-t","2","-ng","-oj","-of",str(output)],stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,timeout=900,check=True)
    with open(str(output)+".json","rb") as stream:
        raw=stream.read(MAX_JSON_BYTES+1)
    if len(raw)>MAX_JSON_BYTES:
        raise ValueError("transcription output too large")
    language,vtt=parse_transcript(json.loads(raw),duration_ms)
    return ("ready",language,vtt) if vtt else ("no_speech",None,None)


def process_one(connection,storage,runtime):
    if not runtime or getattr(storage,"PROVIDER",None)!="neon_object_storage":
        return False
    token=str(uuid.uuid4())
    with connection.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",
                    ("mobster:caption-claim:v1",))
        if not cur.fetchone()[0]:
            return False
        # Expired terminal attempts cannot leave an eternal processing row.
        cur.execute("""UPDATE mobster_video_caption SET state='failed',lease_token=NULL,
            lease_until=NULL,updated_at=now()
            WHERE state='processing' AND lease_until<=now() AND attempts>=3""")
        cur.execute("""SELECT 1 FROM mobster_video_caption
            WHERE state='processing' AND lease_until>now() LIMIT 1""")
        if cur.fetchone():
            return False
        cur.execute("""SELECT c.content_id::text,u.storage_object_key,u.verified_sha256,
            u.object_version,u.actual_size_bytes FROM content_item c
            JOIN fluxhub_upload_session u ON u.content_id=c.content_id
            JOIN fluxhub_account a ON a.account_id=c.creator_account_id
            LEFT JOIN mobster_video_caption t ON t.content_id=c.content_id
            WHERE """+SOURCE_GATE+"""
              AND u.actual_size_bytes BETWEEN 1 AND %s
              AND (t.content_id IS NULL OR t.source_sha256<>u.verified_sha256
                  OR t.source_version<>u.object_version
                  OR (t.attempts<3 AND ((t.state='pending' AND t.next_attempt_at<=now())
                      OR (t.state='processing' AND t.lease_until<=now()))))
            ORDER BY c.published_at DESC,c.content_id LIMIT 1 FOR UPDATE OF c SKIP LOCKED""",(MAX_SOURCE,))
        row=cur.fetchone()
        if not row:
            return False
        cid,key,digest,version,size=row
        cur.execute("""INSERT INTO mobster_video_caption
            (content_id,source_sha256,source_version,state,attempts,lease_token,lease_until)
            VALUES (%s,%s,%s,'processing',1,%s,now()+interval '30 minutes')
            ON CONFLICT (content_id) DO UPDATE SET source_sha256=EXCLUDED.source_sha256,
              source_version=EXCLUDED.source_version,state='processing',
              attempts=CASE WHEN mobster_video_caption.source_sha256=EXCLUDED.source_sha256
                  AND mobster_video_caption.source_version=EXCLUDED.source_version
                  THEN mobster_video_caption.attempts+1 ELSE 1 END,
              lease_token=EXCLUDED.lease_token,lease_until=EXCLUDED.lease_until,
              language=NULL,webvtt=NULL,updated_at=now()
            RETURNING attempts""",(cid,digest,version,token))
        attempt=cur.fetchone()[0]
    connection.commit()
    language=vtt=None
    try:
        if storage.get_object_version(key,digest)!=version:
            raise ValueError("source changed")
        with tempfile.TemporaryDirectory(prefix="mobster-captions-") as folder:
            source=Path(folder)/"video"
            download_bounded(storage,key,source,int(size),digest)
            state,language,vtt=transcribe(source,folder,runtime)
        if storage.get_object_version(key,digest)!=version:
            raise ValueError("source changed")
    except Exception:
        state,language,vtt=("failed" if attempt>=3 else "pending"),None,None
    with connection.cursor() as cur:
        cur.execute("""SELECT 1 FROM content_item c
            JOIN fluxhub_upload_session u ON u.content_id=c.content_id
            JOIN fluxhub_account a ON a.account_id=c.creator_account_id
            WHERE c.content_id=%s AND u.verified_sha256=%s AND u.object_version=%s AND """+SOURCE_GATE,
            (cid,digest,version))
        if not cur.fetchone():
            state,language,vtt="failed",None,None
        cur.execute("""UPDATE mobster_video_caption SET state=%s,language=%s,webvtt=%s,
            lease_token=NULL,lease_until=NULL,next_attempt_at=now()+interval '1 hour',updated_at=now()
            WHERE content_id=%s AND lease_token=%s AND lease_until>now()""",
            (state,language,vtt,cid,token))
    return True


def optional_caption(connection, asset_id, viewer):
    """Read a bounded native track only after the original media grant succeeds.

    Recheck source version, publication and viewer authorization independently.
    The grant caller must also validate the enclosing social post if applicable.
    """
    try:
        with connection.transaction():
            with connection.cursor() as cur:
                cur.execute("""SELECT t.language,t.webvtt FROM mobster_video_caption t
                    JOIN content_item c ON c.content_id=t.content_id
                    JOIN fluxhub_upload_session u ON u.content_id=c.content_id
                    JOIN fluxhub_account a ON a.account_id=c.creator_account_id
                    JOIN fluxhub_account viewer ON viewer.account_id=%s AND viewer.account_status='active'
                    WHERE c.content_id=%s AND t.state='ready'
                      AND t.source_sha256=u.verified_sha256 AND t.source_version=u.object_version
                      AND NOT EXISTS (SELECT 1 FROM account_block b
                        WHERE (b.blocker_account_id=viewer.account_id AND b.blocked_account_id=a.account_id)
                           OR (b.blocker_account_id=a.account_id AND b.blocked_account_id=viewer.account_id))
                      AND """+SOURCE_GATE,(viewer,asset_id))
                row=cur.fetchone()
            if not row:
                return None
            language,vtt=row
            if (not isinstance(language,str) or not re.fullmatch(r"[a-z]{2,3}",language)
                    or not isinstance(vtt,str) or not vtt.startswith("WEBVTT\n\n")
                    or not 0<len(vtt.encode("utf-8"))<=MAX_TRACK_BYTES):
                return None
            return {"language":language,"format":"vtt","automatic":True,"text":vtt}
    except Exception:
        return None
