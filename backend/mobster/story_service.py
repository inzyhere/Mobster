"""One publish transaction, immutable order, server clock, authorization on every read."""
import math
import hashlib
import os
import uuid
from .account_privacy import privacy
from .ephemeral_api import Problem, check, enabled, fingerprint, uid
from .temporary_media_store import FileStore, S3StoryStore, open_store, selected_provider, MIB, PART
from .resource_budget import charge,limit
from .feature_activation import active
from .terabox_delivery import byte_range

POLICY={"photoBytes":10*MIB,"videoBytes":32*MIB,"batchBytes":100*MIB,"maxItems":10,
        "maxVideoMs":60000,"partSizeBytes":PART,"lifetimeSeconds":86400}
ACTIVE=""" FROM mobster_story_batch b JOIN mobster_story_segment s USING(batch_id)
 JOIN mobster_story_upload u USING(segment_id) JOIN fluxhub_account a ON a.account_id=b.owner_id
 WHERE b.state='published' AND b.expires_at>clock_timestamp() AND s.deleted_at IS NULL
 AND u.purged_at IS NULL AND u.verified_at IS NOT NULL AND u.provider IN ('private_fs','story_s3','story_b2') AND (u.provider<>'story_b2' OR u.provider_version IS NOT NULL)
 AND (u.provider_expiry IS NULL OR u.provider_expiry>clock_timestamp())
 AND mobster_audience(%s,b.owner_id,b.audience)"""


def storage_ceiling():
    """Explicit physical-space budget; malformed/absent configuration is off."""
    amount=os.getenv("MOBSTER_STORY_STORAGE_BYTES","0")
    return int(amount) if amount.isascii() and amount.isdecimal() and len(amount)<19 else 0


def available(cursor=None):
    if cursor is None:
        return False
    if not (enabled("STORIES") and enabled("STORY_VIEWING") and enabled("EPHEMERAL_BUDGET_ENFORCEMENT")
            and enabled("TEMPORARY_MEDIA_GATEWAY") and enabled("EPHEMERAL_CLEANUP")
            and limit("story_ingress") and limit("story_egress") and storage_ceiling()):
        return False
    if not active(cursor,'stories'):
        return False
    try:
        provider=selected_provider()
        if provider==S3StoryStore.provider and not (enabled('STORY_S3_VERIFIED') and limit('story_provider_read')):
            return False
        if provider=='story_b2':
            from .story_b2_budget import configured
            if not (enabled('STORY_B2_VERIFIED') and configured() and limit('story_provider_read')):
                return False
        open_store(provider)
        return True
    except (OSError,Problem):
        return False


def audience(c,owner,value):
    check(value in ("signed_in","followers"))
    check(value=="followers" or privacy(c,owner)["accountMode"]=="public",403,"followers_required")
    return value


def status(c,owner,batch):
    c.execute("""SELECT state,revision,published_at,expires_at,audience FROM mobster_story_batch
        WHERE batch_id=%s AND owner_id=%s""",(batch,owner))
    row=c.fetchone()
    check(row,404)
    c.execute("""SELECT segment_id,upload_id,position,verified_at IS NOT NULL,
        ARRAY(SELECT part_number FROM mobster_story_upload_part p WHERE p.upload_id=u.upload_id ORDER BY 1)
        FROM mobster_story_segment JOIN mobster_story_upload u USING(segment_id)
        WHERE batch_id=%s ORDER BY position""",(batch,))
    return dict(batchId=batch,state=row[0],revision=row[1],publishedAt=row[2],expiresAt=row[3],audience=row[4],
            uploads=[dict(segmentId=s,uploadId=i,position=p,verified=v,parts=parts,partSizeBytes=PART)
                     for s,i,p,v,parts in c.fetchall()])


def reserve(c,r):
    data=r.body("segments","audience")
    op=r.operation()
    owner=r.owner
    digest=fingerprint(data)
    c.execute("SELECT pg_advisory_xact_lock(hashtextextended('mobster:story:storage',0))")
    c.execute("SELECT account_id FROM fluxhub_account WHERE account_id=%s FOR UPDATE",(owner,))
    c.execute("SELECT batch_id,request_digest FROM mobster_story_batch WHERE owner_id=%s AND client_operation_id=%s",(owner,op))
    previous=c.fetchone()
    if previous:
        check(previous[1]==digest,409,"operation_reused")
        return status(c,owner,previous[0])
    items=data["segments"]
    check(type(items) is list and 1<=len(items)<=10)
    total=0
    for pos,item in enumerate(items):
        check(isinstance(item,dict) and item["position"]==pos)
        mime=item["mimeType"]
        check(mime in ("image/jpeg","image/webp","video/mp4"),415)
        size=item["sizeBytes"]
        check(type(size) is int and 0<size<=POLICY["videoBytes" if mime=="video/mp4" else "photoBytes"],413)
        check(len(bytes.fromhex(item["sha256"]))==32)
        for field in ("caption","altText"):
            check(isinstance(item.get(field,""),str) and len(item.get(field,""))<=500)
        total+=size
    check(total<=POLICY["batchBytes"],413)
    c.execute("""SELECT coalesce(sum(size_bytes*CASE WHEN provider='story_b2' THEN 7 ELSE 2 END),0),coalesce(sum(size_bytes) FILTER(WHERE owner_id=%s),0),
        count(*) FILTER(WHERE owner_id=%s) FROM mobster_story_upload
        JOIN mobster_story_segment USING(segment_id) JOIN mobster_story_batch USING(batch_id)
        WHERE purged_at IS NULL""",(owner,owner))
    held,mine,count=c.fetchone()
    # Keep room for both the uploaded parts and the assembled verified file.
    # Completion and a crash between filesystem and DB commits cannot exceed
    # the physical configured reservation, even with concurrent uploads.
    factor=7 if selected_provider()=='story_b2' else 2
    check(held+factor*total<=storage_ceiling() and
          mine+total<=128*MIB and count+len(items)<=20,429,"story_capacity")
    batch=uuid.uuid4()
    c.execute("""INSERT INTO mobster_story_batch(batch_id,owner_id,client_operation_id,request_digest,audience,expected_segments)
        VALUES(%s,%s,%s,%s,%s,%s)""",(batch,owner,op,digest,audience(c,owner,data["audience"]),len(items)))
    for i,item in enumerate(items):
        segment=uuid.uuid4()
        c.execute("""INSERT INTO mobster_story_segment(segment_id,batch_id,position,caption,alt_text,mime)
            VALUES(%s,%s,%s,%s,%s,%s)""",(segment,batch,i,item.get("caption",""),item.get("altText",""),item["mimeType"]))
        c.execute("""INSERT INTO mobster_story_upload(upload_id,segment_id,size_bytes,digest,provider)
            VALUES(%s,%s,%s,%s,%s)""",(uuid.uuid4(),segment,item["sizeBytes"],bytes.fromhex(item["sha256"]),selected_provider()))
    r.status=201
    return status(c,owner,batch)


def upload(c,r,key,action):
    check(action in ("chunk","complete"),404)
    c.execute("""SELECT s.segment_id,u.size_bytes,u.digest,s.mime,u.verified_at,b.state,u.provider
        FROM mobster_story_upload u JOIN mobster_story_segment s USING(segment_id)
        JOIN mobster_story_batch b USING(batch_id) WHERE b.owner_id=%s AND u.upload_id=%s
        AND u.upload_expires_at>clock_timestamp() AND s.deleted_at IS NULL FOR UPDATE OF b,u""",(r.owner,key))
    row=c.fetchone()
    check(row,404)
    seg,size,digest,mime,verified,state,provider=row
    check(state=="uploading",409)
    if verified:
        return {"verified":True}
    b2=provider=='story_b2'
    store=open_store(provider,budget_factory=r.api.connection_factory) if b2 else open_store(provider)
    parts=math.ceil(size/PART)
    if action=="chunk":
        number=int(r.env["HTTP_X_PART_NUMBER"])
        length=int(r.env["CONTENT_LENGTH"])
        check(1<=number<=parts and length==min(PART,size-(number-1)*PART),413)
        check(r.env["CONTENT_TYPE"].split(";")[0]=="application/octet-stream",415)
        data=r.env["wsgi.input"].read(length)
        check(len(data)==length)
        checksum=hashlib.sha256(data).digest()
        c.execute("SELECT checksum FROM mobster_story_upload_part WHERE upload_id=%s AND part_number=%s",(key,number))
        old=c.fetchone()
        if old:
            check(old[0]==checksum,409,"part_conflict")
        else:
            charge(c,"story_ingress",length)
            version=store.stage(key,number,data)
            c.execute("""INSERT INTO mobster_story_upload_part(upload_id,part_number,size_bytes,checksum,provider_version)
                VALUES(%s,%s,%s,%s,%s)""",(key,number,length,checksum,version if b2 else None))
        return {"partNumber":number,"bytes":length}
    c.execute("SELECT count(*) FROM mobster_story_upload_part WHERE upload_id=%s",(key,))
    check(c.fetchone()[0]==parts,409,"missing_parts")
    if provider in (S3StoryStore.provider,'story_b2'):
        charge(c,'story_provider_read',size)
    if b2:
        c.execute("""SELECT part_number,provider_version,size_bytes FROM mobster_story_upload_part
            WHERE upload_id=%s ORDER BY part_number""",(key,))
        duration,version=store.verify(key,{number:(version,nbytes) for number,version,nbytes in c.fetchall()},digest,mime)
    else:
        duration,version=store.verify(key,parts,digest,mime),None
    c.execute("UPDATE mobster_story_segment SET duration_ms=%s WHERE segment_id=%s",(duration,seg))
    c.execute("UPDATE mobster_story_upload SET verified_at=now(),provider_version=%s WHERE upload_id=%s",(version,key))
    return {"verified":True,"durationMs":duration}


def mutate(c,r,batch,action):
    c.execute("""SELECT state,expected_segments,revision FROM mobster_story_batch
        WHERE owner_id=%s AND batch_id=%s FOR UPDATE""",(r.owner,batch))
    row=c.fetchone()
    check(row,404)
    state,expected,revision=row
    if r.method=="POST" and action=="publish":
        if state=="published":
            return status(c,r.owner,batch)
        check(enabled("STORY_UPLOAD") and state=="uploading",409)
        c.execute("""SELECT count(*) FROM mobster_story_segment JOIN mobster_story_upload USING(segment_id)
          WHERE batch_id=%s AND verified_at IS NOT NULL AND upload_expires_at>clock_timestamp()
          AND deleted_at IS NULL AND (provider<>'story_b2' OR provider_version IS NOT NULL) AND (provider_expiry IS NULL OR provider_expiry>=now()+interval '24 hours')""",(batch,))
        check(c.fetchone()[0]==expected,409,"incomplete_story")
        c.execute("""UPDATE mobster_story_batch SET state='published',revision=revision+1,published_at=now(),
            expires_at=now()+interval '24 hours' WHERE batch_id=%s""",(batch,))
    elif r.method=="PATCH" and not action:
        body=r.body("expectedRevision","audience")
        check(revision==body["expectedRevision"] and state=="published",409)
        c.execute("""UPDATE mobster_story_batch SET audience=%s,revision=revision+1
            WHERE batch_id=%s AND expires_at>clock_timestamp()""",(audience(c,r.owner,body["audience"]),batch))
        check(c.rowcount,410)
    elif r.method=="DELETE" and action=="cancel":
        check(state in ("uploading","cancelled"),409,"already_published")
        c.execute("UPDATE mobster_story_batch SET state='cancelled',deleted_at=now() WHERE batch_id=%s",(batch,))
    elif r.method=="DELETE" and not action:
        c.execute("""UPDATE mobster_story_batch SET state=CASE WHEN state='uploading' THEN 'cancelled' ELSE 'deleted' END,
            deleted_at=now(),revision=revision+1 WHERE batch_id=%s AND state IN ('published','uploading')""",(batch,))
    else:
        raise Problem()
    c.execute("SELECT mobster_realtime_emit(%s,'content')",(r.owner,))
    return status(c,r.owner,batch)

def media(c,r,key):
    check(active(c,'stories'),503,"stories_disabled")
    c.execute("SELECT u.upload_id,u.size_bytes,s.mime,u.provider"+ACTIVE+" AND segment_id=%s",(r.owner,key))
    row=c.fetchone()
    check(row,404)
    upload_id,size,mime,provider=row
    b2=provider=='story_b2'
    version=None
    if b2:
        c.execute("SELECT provider_version FROM mobster_story_upload WHERE upload_id=%s",(upload_id,))
        version=c.fetchone()[0]
        check(version,503,"story_version_missing")
    header=r.env.get("HTTP_RANGE")
    try:
        first,last=byte_range(header,size)
    except ValueError:
        raise Problem(416,"invalid_range")
    length=last-first+1
    if r.method!="HEAD":
        charge(c,"story_egress",length)
        if provider in (S3StoryStore.provider,'story_b2'):
            charge(c,"story_provider_read",length)
    store=open_store(provider,budget_factory=r.api.connection_factory) if b2 else open_store(provider)
    def stream():
        offset=first
        while offset<=last:
            # Never keep a snapshot, cursor or pool checkout while a client is reading.
            with r.api.connection_factory() as db, db.cursor() as gate:
                if not active(gate,'stories'):
                    return
                gate.execute("SELECT 1"+ACTIVE+""" AND segment_id=%s AND EXISTS(
                  SELECT FROM fluxhub_auth_session WHERE session_id=%s AND revoked_at IS NULL
                  AND access_expires_at>clock_timestamp())""",(r.owner,key,r.session))
                if not gate.fetchone():
                    return
            size=min(512*1024,last-offset+1)
            try:
                chunk=store.read(upload_id,offset,size,version) if b2 else store.read(upload_id,offset,size)
            except (OSError,Problem):
                return
            if not chunk:
                return
            yield chunk
            offset+=len(chunk)
    def respond(start):
        headers=[("Cache-Control","private, no-store"),("Vary","Authorization"),("Accept-Ranges","bytes"),("Content-Type",mime),
                 ("Content-Length",str(length)),("X-Content-Type-Options","nosniff")]
        if header:
            headers.append(("Content-Range",f"bytes {first}-{last}/{size}"))
        start("206 Partial Content" if header else "200 OK",headers)
        return [] if r.method=="HEAD" else stream()
    return respond


def item(segment,batch,creator,name,pos,mime,duration,caption,alt,published,expiry,audience,seen):
    return dict(segmentId=segment,batchId=batch,creatorId=creator,username=name,position=pos,mimeType=mime,
        durationMs=duration,caption=caption,altText=alt,publishedAt=published.isoformat(),expiresAt=expiry.isoformat(),
        audience=audience,seen=seen)


def delete_segment(c,owner,key):
    c.execute("""UPDATE mobster_story_segment s SET deleted_at=coalesce(s.deleted_at,now())
        FROM mobster_story_batch b WHERE b.batch_id=s.batch_id AND b.owner_id=%s AND s.segment_id=%s
        AND b.state='published' RETURNING b.batch_id""",(owner,key))
    check(c.fetchone(),404)
    c.execute("SELECT mobster_realtime_emit(%s,'content')",(owner,))
    return {"removed":True}


def handle(c,r):
    owner,method,path=r.owner,r.method,r.route
    # Disable admissions/playback immediately when infrastructure is unsafe.
    # Owners can still revoke existing data and cancel interrupted uploads;
    # no external storage must be reachable to remove access in PostgreSQL.
    if len(path)==3 and path[1]=="batches" and method=="GET":
        return status(c,owner,uid(path[2]))
    if len(path) in (3,4) and path[1]=="batches" and method=="DELETE":
        return mutate(c,r,uid(path[2]),path[3] if len(path)==4 else "")
    if len(path)==3 and path[1]=="segments" and method=="DELETE":
        return delete_segment(c,owner,uid(path[2]))
    check(available(c),503,"stories_disabled")
    if r.path=="stories/policy" and method=="GET":
        return POLICY
    if r.path=="stories/batches" and method=="POST":
        check(enabled("STORY_UPLOAD"),503)
        return reserve(c,r)
    if r.path=="stories/tray" and method=="GET":
        from .creator_assets import AVATAR_GATE
        return r.page(c,"""SELECT owner_id,a.username,count(*),bool_or(NOT EXISTS(
            SELECT FROM mobster_story_view v WHERE v.segment_id=s.segment_id AND v.viewer_id=%s)) AS unread,
            min(b.expires_at), (SELECT c.content_id FROM mobster_profile_avatar av
              JOIN content_item c ON c.content_id=av.asset_id AND c.creator_account_id=av.account_id
              WHERE av.account_id=b.owner_id AND """+AVATAR_GATE+""")"""+ACTIVE+""" AND (owner_id=%s OR EXISTS(SELECT FROM account_follow
              WHERE follower_account_id=%s AND followed_account_id=owner_id))
            GROUP BY owner_id,a.username ORDER BY (owner_id=%s) DESC,unread DESC,max(b.published_at) DESC,owner_id""",
            [owner]*5,lambda i,n,total,unread,expiry,avatar:dict(creatorId=i,username=n,count=total,unread=unread,
            expiresAt=expiry.isoformat(),avatarAssetId=str(avatar) if avatar else None))
    check(len(path) in (3,4),404)
    key=uid(path[2])
    action=path[3] if len(path)==4 else ""
    if path[1]=="batches":
        if method=="GET" and not action:
            return status(c,owner,key)
        return mutate(c,r,key,action)
    if path[1]=="uploads" and method=="POST":
        check(enabled("STORY_UPLOAD"),503)
        return upload(c,r,key,action)
    check(path[1] in ("segments","creators"),404)
    if method=="GET" and not action:
        query="""SELECT segment_id,batch_id,owner_id,a.username,s.position,s.mime,s.duration_ms,s.caption,
              s.alt_text,b.published_at,b.expires_at,b.audience, EXISTS(SELECT FROM mobster_story_view v
                WHERE v.segment_id=s.segment_id AND v.viewer_id=%s)"""+ACTIVE
        if path[1]=="creators":
            return r.page(c,query+" AND owner_id=%s ORDER BY b.published_at,batch_id,s.position",
                          (owner,owner,key),item)
        c.execute(query+" AND segment_id=%s",(owner,owner,key))
        row=c.fetchone()
        check(row,404)
        return item(*row)
    check(path[1]=="segments",404)
    if action=="media" and method in ("GET","HEAD"):
        return media(c,r,key)
    c.execute("SELECT owner_id"+ACTIVE+" AND segment_id=%s",(owner,key))
    row=c.fetchone()
    check(row,404)
    if action=="view" and method=="POST":
        if owner!=str(row[0]):
            c.execute("""INSERT INTO mobster_story_view(segment_id,viewer_id) VALUES(%s,%s)
                ON CONFLICT DO NOTHING""",(key,owner))
        return {"seen":True}
    if action=="views" and method=="GET":
        check(str(row[0])==owner,404)
        return r.page(c,"""SELECT viewer_id,username,first_view_at,count(*) OVER() FROM mobster_story_view
            JOIN fluxhub_account ON account_id=viewer_id WHERE segment_id=%s
            AND account_status='active' AND NOT EXISTS(SELECT FROM account_block WHERE
              (blocker_account_id,blocked_account_id) IN ((viewer_id,%s),(%s,viewer_id)))
            ORDER BY first_view_at DESC,viewer_id""",(key,owner,owner),
            lambda i,n,t,total:dict(accountId=i,username=n,viewedAt=t.isoformat(),total=total))
    if method=="POST" and action=="report":
        reason=r.body("reason")["reason"]
        check(reason in ("spam","harassment","sexual_content","violence","other"))
        c.execute("""INSERT INTO mobster_story_report(segment_id,reporter,reason) VALUES(%s,%s,%s)
            ON CONFLICT DO NOTHING""",(key,owner,reason))
        return {"accepted":True}
    raise Problem()
