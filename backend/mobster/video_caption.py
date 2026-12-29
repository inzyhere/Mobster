"""Local multilingual transcription. No network inference or translation."""
import html
import hashlib
import time
from contextlib import closing
import json
import os
import re
import shutil
import subprocess
import tempfile
import uuid
import wave
from pathlib import Path

from .video_thumbnail import download_bounded

MAX_SOURCE = 128 * 1024**2
MAX_SECONDS = 3600
WINDOW_MS = 300000
MAX_TRACK_BYTES = 262144
MAX_JSON_BYTES = 2 * 1024**2
DEFAULT_DAILY_BYTES = 256 * 1024**2
MAX_DAILY_BYTES = 2 * 1024**3
MAX_WINDOWS_PER_BATCH = 3


def timestamp(ms):
    hours, rest = divmod(ms,3600000)
    minutes, rest = divmod(rest,60000)
    seconds, millis = divmod(rest,1000)
    return f"{hours:02}:{minutes:02}:{seconds:02}.{millis:03}"


def parse_transcript(doc, duration_ms, *, offset_ms=0):
    if type(offset_ms) is not int or offset_ms<0 or offset_ms+duration_ms>MAX_SECONDS*1000:
        raise ValueError("invalid caption offset")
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
        cues.extend([timestamp(start+offset_ms)+" --> "+timestamp(end+offset_ms),html.escape(text,quote=False),""])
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
    if not model or not Path(model).is_file() or not shutil.which(executable) or not shutil.which("ffmpeg") or not shutil.which("ffprobe"):
        return None
    return executable,model


def merge_window(partial, weights, language, vtt, window_ms):
    """Keep a single bounded VTT header and deterministic dominant-language label."""
    weights = dict(weights)
    if vtt:
        if not vtt.startswith("WEBVTT\n\n") or (partial and not partial.startswith("WEBVTT\n\n")):
            raise ValueError("invalid window track")
        partial = (partial + vtt[len("WEBVTT\n\n"):]) if partial else vtt
        weights[language] = weights.get(language,0)+window_ms
    if len(partial.encode("utf-8"))>MAX_TRACK_BYTES:
        raise OverflowError("complete caption track exceeds delivery bound")
    return partial,weights


def transcribe_window(source, folder, runtime, start_ms, expected_duration):
    """Decode bounded local PCM on the media timeline; infer only the next window."""
    audio=Path(folder)/"audio.wav"
    chunk=Path(folder)/"window.wav"
    output=Path(folder)/"transcript"
    # Folder is private to this claimed batch. Reuse only its fully decoded PCM.
    if not audio.is_file():
        probe = subprocess.run(["ffprobe","-v","error","-protocol_whitelist","file",
            "-select_streams","a:0","-show_entries","stream=index","-of","json",str(source)],
            capture_output=True,timeout=30,check=True)
        if not json.loads(probe.stdout).get("streams"):
            if start_ms:
                raise ValueError("source audio disappeared")
            return "no_speech",None,None,0,None
        # First_pts pads leading audio delay and keeps discontinuities on the
        # media timeline. Bound even malformed or unexpectedly long input.
        subprocess.run(["ffmpeg","-nostdin","-v","error","-y","-protocol_whitelist","file",
            "-threads","1","-max_alloc","67108864","-i",str(source),"-map","0:a:0",
            "-vn","-sn","-dn","-af","aresample=16000:async=1:first_pts=0",
            "-ac","1","-ar","16000","-c:a","pcm_s16le","-t",str(MAX_SECONDS+1),str(audio)],
            stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=180,check=True)
    with wave.open(str(audio),"rb") as wav:
        if (wav.getframerate(),wav.getnchannels(),wav.getsampwidth())!=(16000,1,2):
            raise ValueError("unexpected PCM format")
        total=wav.getnframes()
        duration=(total+15)//16
        if duration>MAX_SECONDS*1000:
            return "unsupported",None,None,0,None
        if not duration:
            return "no_speech",None,None,0,None
        if expected_duration is not None and expected_duration!=duration:
            raise ValueError("source audio duration changed")
        if not 0<=start_ms<duration:
            raise ValueError("invalid caption checkpoint")
        end_ms=min(duration,start_ms+WINDOW_MS)
        start_sample=start_ms*16
        end_sample=min(total,end_ms*16)
        wav.setpos(start_sample)
        raw=wav.readframes(end_sample-start_sample)
        if len(raw)!=(end_sample-start_sample)*2:
            raise ValueError("incomplete PCM window")
    if not any(raw):
        return "window",None,None,end_ms,duration
    with wave.open(str(chunk),"wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(16000)
        wav.writeframes(raw)
    executable,model=runtime
    Path(str(output)+".json").unlink(missing_ok=True)
    subprocess.run([executable,"-m",model,"-f",str(chunk),"-l","auto",
        "-t","2","-ng","-oj","-of",str(output)],stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,timeout=900,check=True)
    with open(str(output)+".json","rb") as stream:
        payload=stream.read(MAX_JSON_BYTES+1)
    if len(payload)>MAX_JSON_BYTES:
        raise ValueError("transcription output too large")
    language,vtt=parse_transcript(json.loads(payload),end_ms-start_ms,offset_ms=start_ms)
    return "window",language,vtt,end_ms,duration


def configured_terabox(connect):
    # Public playback approval alone is not background transcription approval.
    if os.getenv("MOBSTER_TERABOX_CAPTION_PROCESSING_APPROVED")!="true":
        return None
    from .terabox import TeraBox
    cloud=TeraBox.configured(connect)
    return cloud if cloud and cloud.accounts else None


def traffic_limit():
    limit=int(os.getenv("MOBSTER_CAPTION_DAILY_SOURCE_BYTES",str(DEFAULT_DAILY_BYTES)))
    if not 0<=limit<=MAX_DAILY_BYTES:
        raise ValueError("invalid caption traffic budget")
    return limit


def reserve_traffic(cur, size, limit):
    if type(size) is not int or not 1<=size<=limit:
        return False
    cur.execute("""INSERT INTO mobster_caption_daily_traffic AS t(utc_day,bytes_reserved)
        VALUES ((now() AT TIME ZONE 'UTC')::date,%s)
        ON CONFLICT (utc_day) DO UPDATE SET bytes_reserved=t.bytes_reserved+EXCLUDED.bytes_reserved
        WHERE t.bytes_reserved<=%s""",(size,limit-size))
    return cur.rowcount==1


def creator_source_transfer(cloud, owner, upload, provider_version, size):
    from .creator_multipart_store import load_multipart_target
    from .terabox_transfer import Transfer
    with cloud.connect() as db:
        target,subject,state,_,namespace=load_multipart_target(db,owner,upload)
    if (target.provider!="terabox" or state!="completed" or target.size_bytes!=size
            or namespace!=cloud.namespace or not cloud.approved(subject)
            or not isinstance(provider_version,str) or not provider_version.isdigit()
            or size>cloud.limit):
        raise ValueError("approved creator source unavailable")
    transfer=Transfer(cloud,owner,target.connection_id,expected_provider="terabox",
        expected_subject=subject,expected_bucket=target.bucket,expected_bucket_id=namespace)
    return transfer,target,subject,namespace


def download_terabox(cloud, owner, upload, provider_version, size, digest, destination):
    """Use only the existing approved relay. No arbitrary URL or token export."""
    from .creator_multipart_store import load_multipart_target
    if size>cloud.remaining():
        raise ValueError("creator relay budget unavailable")
    transfer,target,subject,namespace=creator_source_transfer(cloud,owner,upload,provider_version,size)
    # The provider adapter verifies exact fs_id/path/size and charges its own
    # shared traffic budget before reading the range. Verify the complete hash.
    observed=hashlib.sha256()
    total=0
    deadline=time.monotonic()+180
    with open(destination,"wb") as output, closing(transfer.read(target,provider_version,0,size-1)) as chunks:
        for chunk in chunks:
            total+=len(chunk)
            if total>size or time.monotonic()>deadline:
                raise ValueError("creator source transfer exceeded bound")
            observed.update(chunk)
            output.write(chunk)
    if total!=size or observed.hexdigest()!=digest:
        raise ValueError("creator source integrity mismatch")
    # Recheck current authorization and file identity after transfer.
    with cloud.connect() as db:
        current,current_subject,current_state,_,current_namespace=load_multipart_target(db,owner,upload)
    if (current!=target or current_subject!=subject or current_state!="completed"
            or current_namespace!=namespace):
        raise ValueError("creator source changed")
    transfer.link(target,provider_version)


def process_one(connection,storage,runtime,*,terabox=None,should_stop=lambda: False):
    platform=getattr(storage,"PROVIDER",None)=="neon_object_storage"
    if should_stop() or not runtime or not (platform or terabox):
        return False
    limit=traffic_limit()
    if not limit:
        return False
    creator_limit=0
    if terabox:
        try:
            creator_limit=min(terabox.limit,terabox.remaining())
        except Exception:
            # Provider metadata outages must not prevent platform inference.
            terabox=None
    token=str(uuid.uuid4())
    with connection.cursor() as cur:
        cur.execute("SELECT pg_try_advisory_xact_lock(hashtextextended(%s,0))",
                    ("mobster:caption-claim:v1",))
        if not cur.fetchone()[0]:
            return False
        # Expired terminal attempts cannot leave an eternal processing row.
        cur.execute("""UPDATE mobster_video_caption SET state='failed',lease_token=NULL,
            lease_until=NULL,partial_vtt='',language_weights='{}',updated_at=now()
            WHERE state='processing' AND lease_until<=now() AND attempts>=3""")
        cur.execute("""SELECT 1 FROM mobster_video_caption
            WHERE state='processing' AND lease_until>now() LIMIT 1""")
        if cur.fetchone():
            return False
        cur.execute("""SELECT s.content_id::text,s.source_ref,s.source_sha256,
            s.source_version,s.size_bytes,s.provider,s.owner_id::text,s.provider_version
            FROM mobster_caption_source s JOIN content_item c ON c.content_id=s.content_id
            LEFT JOIN mobster_video_caption t ON t.content_id=s.content_id
            LEFT JOIN mobster_caption_daily_traffic d ON d.utc_day=(now() AT TIME ZONE 'UTC')::date
            WHERE s.size_bytes BETWEEN 1 AND LEAST(%s,%s-COALESCE(d.bytes_reserved,0))
              AND ((%s AND s.provider='neon_object_storage')
                   OR (s.provider='terabox' AND s.size_bytes<=%s
                       AND s.subject_hash=ANY(%s::text[]) AND s.namespace=%s))
              AND (t.content_id IS NULL OR t.source_sha256<>s.source_sha256
                  OR t.source_version<>s.source_version
                  OR (t.attempts<3 AND ((t.state='pending' AND t.next_attempt_at<=now())
                      OR (t.state='processing' AND t.lease_until<=now()))))
            ORDER BY (t.processed_ms>0) DESC NULLS LAST,s.published_at,s.content_id
            LIMIT 1 FOR UPDATE OF c SKIP LOCKED""",(MAX_SOURCE,limit,platform,creator_limit,
            sorted(terabox.accounts) if terabox else [],terabox.namespace if terabox else None))
        row=cur.fetchone()
        if not row:
            return False
        cid,key,digest,version,size,provider,owner,provider_version=row
        size=int(size)
        if not reserve_traffic(cur,size,limit):
            return False
        cur.execute("""INSERT INTO mobster_video_caption
            (content_id,source_sha256,source_version,state,attempts,lease_token,lease_until)
            VALUES (%s,%s,%s,'processing',1,%s,now()+interval '30 minutes')
            ON CONFLICT (content_id) DO UPDATE SET source_sha256=EXCLUDED.source_sha256,
              source_version=EXCLUDED.source_version,state='processing',
              attempts=CASE WHEN mobster_video_caption.source_sha256=EXCLUDED.source_sha256
                  AND mobster_video_caption.source_version=EXCLUDED.source_version
                  THEN mobster_video_caption.attempts+1 ELSE 1 END,
              lease_token=EXCLUDED.lease_token,lease_until=EXCLUDED.lease_until,
              language=NULL,webvtt=NULL,updated_at=now(),
              processed_ms=CASE WHEN mobster_video_caption.source_sha256=EXCLUDED.source_sha256
                  AND mobster_video_caption.source_version=EXCLUDED.source_version
                  THEN mobster_video_caption.processed_ms ELSE 0 END,
              audio_duration_ms=CASE WHEN mobster_video_caption.source_sha256=EXCLUDED.source_sha256
                  AND mobster_video_caption.source_version=EXCLUDED.source_version
                  THEN mobster_video_caption.audio_duration_ms ELSE NULL END,
              partial_vtt=CASE WHEN mobster_video_caption.source_sha256=EXCLUDED.source_sha256
                  AND mobster_video_caption.source_version=EXCLUDED.source_version
                  THEN mobster_video_caption.partial_vtt ELSE '' END,
              language_weights=CASE WHEN mobster_video_caption.source_sha256=EXCLUDED.source_sha256
                  AND mobster_video_caption.source_version=EXCLUDED.source_version
                  THEN mobster_video_caption.language_weights ELSE '{}'::jsonb END
            RETURNING attempts,processed_ms,audio_duration_ms,partial_vtt,language_weights""",(cid,digest,version,token))
        attempt,start_ms,duration,partial,weights=cur.fetchone()
    connection.commit()
    # One source transfer per bounded batch; commit each successful window
    # before starting the next one. A process crash loses only the current window.
    with tempfile.TemporaryDirectory(prefix="mobster-captions-") as folder:
        source=Path(folder)/"video"
        downloaded=False
        for index in range(MAX_WINDOWS_PER_BATCH):
            language=vtt=None
            end_ms=start_ms
            reset_attempts=False
            try:
                if provider=="neon_object_storage":
                    if storage.get_object_version(key,digest)!=version:
                        raise ValueError("source changed")
                    if not downloaded:
                        download_bounded(storage,key,source,size,digest)
                elif provider=="terabox" and terabox is not None:
                    if not downloaded:
                        download_terabox(terabox,owner,key,provider_version,size,digest,source)
                    else:
                        transfer,target,_,_=creator_source_transfer(terabox,owner,key,provider_version,size)
                        transfer.link(target,provider_version)
                else:
                    raise ValueError("source provider unavailable")
                downloaded=True
                outcome,segment_language,segment_vtt,new_end,new_duration=transcribe_window(
                    source,folder,runtime,start_ms,duration)
                if provider=="neon_object_storage" and storage.get_object_version(key,digest)!=version:
                    raise ValueError("source changed")
                if outcome=="window":
                    merged,new_weights=merge_window(partial,weights,segment_language,segment_vtt,new_end-start_ms)
                    partial,weights,end_ms,duration=merged,new_weights,new_end,new_duration
                    reset_attempts=True
                    if end_ms<duration:
                        state="pending"
                    elif partial:
                        state="ready"
                        language=max(weights,key=lambda key:(weights[key],key))
                        vtt=partial
                    else:
                        state="no_speech"
                else:
                    state=outcome
            except OverflowError:
                state="unsupported"
            except Exception:
                state,language,vtt=("failed" if attempt>=3 else "pending"),None,None

            with connection.cursor() as cur:
                # Recheck the current publication and connection before storing
                # any cues and before allowing another local inference window.
                cur.execute("""SELECT 1 FROM mobster_caption_source
                    WHERE content_id=%s AND source_sha256=%s AND source_version=%s
                      AND provider=%s AND owner_id=%s""",(cid,digest,version,provider,owner))
                if not cur.fetchone():
                    state,language,vtt="failed",None,None
                continuing=(state=="pending" and reset_attempts and
                            index+1<MAX_WINDOWS_PER_BATCH and not should_stop())
                if state!="pending":
                    partial,weights="",{}
                cur.execute("""UPDATE mobster_video_caption SET state=%s,language=%s,webvtt=%s,
                    processed_ms=%s,audio_duration_ms=%s,partial_vtt=%s,language_weights=%s::jsonb,
                    attempts=CASE WHEN %s THEN 1 WHEN %s THEN 0 ELSE attempts END,
                    lease_token=CASE WHEN %s THEN lease_token ELSE NULL END,
                    lease_until=CASE WHEN %s THEN now()+interval '30 minutes' ELSE NULL END,
                    next_attempt_at=now()+CASE WHEN %s THEN interval '1 minute' ELSE interval '1 hour' END,
                    updated_at=now()
                    WHERE content_id=%s AND lease_token=%s AND lease_until>now()""",
                    ("processing" if continuing else state,language,vtt,end_ms,duration,partial,json.dumps(weights),
                     continuing,reset_attempts,continuing,continuing,reset_attempts,cid,token))
                applied=cur.rowcount==1
            connection.commit()
            if not applied or not continuing:
                break
            start_ms=end_ms
            attempt=1
    return True


def optional_caption(connection, asset_id, viewer):
    """Read a bounded native track only after the original media grant succeeds.

    Recheck source version, publication and viewer authorization independently.
    The grant caller must also validate the enclosing social post if applicable.
    """
    try:
        with connection.transaction():
            from .private_media_gateway import protected_asset
            if protected_asset(connection,asset_id):
                return None
            with connection.cursor() as cur:
                cur.execute("""SELECT t.language,t.webvtt FROM mobster_video_caption t
                    JOIN mobster_caption_source s ON s.content_id=t.content_id
                    JOIN fluxhub_account viewer ON viewer.account_id=%s AND viewer.account_status='active'
                    WHERE s.content_id=%s AND t.state='ready'
                      AND t.source_sha256=s.source_sha256 AND t.source_version=s.source_version
                      AND NOT EXISTS (SELECT 1 FROM account_block b
                        WHERE (b.blocker_account_id=viewer.account_id AND b.blocked_account_id=s.owner_id)
                           OR (b.blocker_account_id=s.owner_id AND b.blocked_account_id=viewer.account_id))""",
                    (viewer,asset_id))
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
