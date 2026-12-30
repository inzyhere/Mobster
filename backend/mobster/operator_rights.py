"""Authorized reference hashes and candidate-only matching.

Server-derived exact SHA-256 of already verified, independently rights-cleared
Mobster uploads. Never fetch external content, store protected recordings,
treat an identical fingerprint as proof of infringement, or auto-hide matches.
Mutations require operator signed admission and exact step-up, with immutable
audit in the caller's transaction.
"""
from __future__ import annotations
import datetime as dt
import re
import uuid
from .operator_cases import CaseConflict,CaseUnavailable,revision

_STATES={'pending','approved','retired'}
_REASONS={'owns','authorized','licensed','permission'}
_ASSET="""SELECT ci.media_type,u.verified_sha256,u.object_version,ci.creator_account_id
 FROM content_item ci JOIN fluxhub_account a ON a.account_id=ci.creator_account_id AND a.account_status='active'
 JOIN fluxhub_upload_session u ON u.content_id=ci.content_id AND u.creator_account_id=ci.creator_account_id
 JOIN content_asset_rights_declaration d ON d.content_id=ci.content_id AND d.creator_account_id=ci.creator_account_id
 WHERE ci.content_id=%s AND d.declaration_id=%s AND ci.creator_account_id<>%s
 AND ci.source_type='catalogue_asset' AND ci.media_type IN ('image','audio','video') AND ci.visibility='public'
 AND ci.publication_state='published' AND ci.moderation_state='approved' AND ci.rights_state='cleared'
 AND ci.safety_state='clean' AND ci.availability_state='available' AND ci.deleted_at IS NULL AND ci.post_job IS NULL
 AND NOT EXISTS(SELECT 1 FROM mobster_account_privacy p WHERE p.account_id=ci.creator_account_id AND p.account_mode='private')
 AND u.state='verified' AND u.verified_sha256 IS NOT NULL AND u.object_version LIKE 'sha256:'||u.verified_sha256||':%%'
 AND d.review_state='accepted' AND d.attested AND d.rights_basis IN ('owns','authorized','licensed','permission')
 AND d.reviewer_account_id IS NOT NULL AND d.reviewer_account_id<>d.creator_account_id
 AND NOT EXISTS(SELECT 1 FROM content_asset_rights_declaration d2
    WHERE d2.content_id=d.content_id AND d2.declaration_version>d.declaration_version)
 AND (SELECT s.verdict FROM content_safety_assessment s WHERE s.content_id=ci.content_id AND s.sha256=u.verified_sha256
       ORDER BY s.scanned_at DESC,s.assessment_id DESC LIMIT 1)='clean'
"""
_COLUMNS="reference_id,content_id,declaration_id,media_type,territory,valid_from,valid_until,state,revision,created_at"


def _date(value):
    if not isinstance(value,str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}',value):
        raise ValueError('invalid rights date')
    return dt.date.fromisoformat(value)


def register_input(data):
    if not isinstance(data,dict) or set(data)!={'contentId','declarationId','territory','validFrom','validUntil','proofSha256'}:
        raise ValueError('invalid reference request')
    territory=data['territory']
    proof=data['proofSha256']
    if not isinstance(territory,str) or not re.fullmatch(r'WORLD|[A-Z]{2}',territory):
        raise ValueError('invalid territory label')
    if not isinstance(proof,str) or not re.fullmatch(r'[a-f0-9]{64}',proof):
        raise ValueError('verified rights proof digest required')
    start,end=_date(data['validFrom']),_date(data['validUntil'])
    if not start<end or (end-start).days>1830:
        raise ValueError('invalid validity window')
    return dict(content_id=uuid.UUID(data['contentId']),declaration_id=uuid.UUID(data['declarationId']),
                territory=territory,valid_from=start,valid_until=end,proof_digest=bytes.fromhex(proof))


def action_input(data):
    if not isinstance(data,dict) or set(data)!={'expectedRevision','action'} or data['action'] not in ('approve','retire'):
        raise ValueError('invalid reference action')
    return {'expected':revision(data['expectedRevision']),'action':data['action']}


def query_input(query,*,matches=False):
    if not isinstance(query,str) or len(query)>160:
        raise ValueError('invalid reference query')
    values={}
    if query:
        for piece in query.split('&'):
            if not re.fullmatch(r'(limit|cursor|state)=[a-z0-9-]+',piece):
                raise ValueError('invalid reference query')
            k,v=piece.split('=',1)
            if k in values or (matches and k=='state'):
                raise ValueError('invalid reference query')
            values[k]=v
    limit=values.get('limit','25')
    if not re.fullmatch(r'[1-9][0-9]?',limit) or not 1<=int(limit)<=50:
        raise ValueError('invalid reference limit')
    result={'limit':int(limit),'cursor':None}
    if 'cursor' in values:
        result['cursor']=uuid.UUID(values['cursor'])
        if str(result['cursor'])!=values['cursor']:
            raise ValueError('invalid cursor')
    if not matches:
        state=values.get('state','pending')
        if state not in _STATES: raise ValueError('invalid reference state')
        result['state']=state
    return result


def _project(row,detail=False):
    r={'referenceId':str(row[0]),'mediaType':row[3],'territory':row[4],'validFrom':row[5].isoformat(),
       'validUntil':row[6].isoformat(),'state':row[7],'revision':row[8],'createdAt':row[9].isoformat(),
       'algorithm':'verified-sha256-exact'}
    if detail:r.update(contentId=str(row[1]),declarationId=str(row[2]))
    return r


def _event_ready(cur):
    cur.execute("""WITH target AS (SELECT oid,relowner FROM pg_catalog.pg_class
       WHERE oid=pg_catalog.to_regclass('mobster_operator_rights_event') AND relkind='r'),
       roles AS (SELECT oid,rolsuper,rolcreaterole,rolbypassrls FROM pg_catalog.pg_roles
       WHERE rolname IN(current_user,session_user) OR pg_catalog.pg_has_role(current_user,oid,'MEMBER')
          OR pg_catalog.pg_has_role(session_user,oid,'MEMBER'))
       SELECT EXISTS(SELECT 1 FROM target WHERE pg_catalog.has_table_privilege(current_user,target.oid,'INSERT') AND
        NOT EXISTS(SELECT 1 FROM roles WHERE rolsuper OR rolcreaterole OR rolbypassrls
        OR pg_catalog.pg_has_role(roles.oid,target.relowner,'MEMBER')
        OR pg_catalog.has_table_privilege(roles.oid,target.oid,'UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
        OR pg_catalog.has_any_column_privilege(roles.oid,target.oid,'UPDATE,REFERENCES')))""")
    if cur.fetchone()!=(True,): raise RuntimeError('immutable rights event unavailable')


def _event(cur,admission,identifier,revision,action):
    cur.execute("""INSERT INTO mobster_operator_rights_event(event_id,reference_id,revision,actor_id,session_id,action)
                    VALUES (%s,%s,%s,%s,%s,%s)""",(uuid.uuid4(),identifier,revision,admission.account_id,admission.session_id,action))


def _asset(cur,admission,content,declaration,*,lock=True):
    cur.execute(_ASSET+(" FOR UPDATE OF ci,u,d" if lock else ""),(content,declaration,admission.account_id))
    row=cur.fetchone()
    if row is None:
        raise CaseConflict('independent accepted rights and verified public source required')
    return row


def register(connection,admission,*,content_id,declaration_id,territory,valid_from,valid_until,proof_digest):
    identifier=uuid.uuid4()
    with connection.cursor() as cur:
        _event_ready(cur)
        media,digest,version,_=_asset(cur,admission,content_id,declaration_id)
        if proof_digest==bytes.fromhex(digest):raise CaseConflict('rights proof digest must be separate from media digest')
        cur.execute("SELECT (clock_timestamp() AT TIME ZONE 'UTC')::date")
        if valid_until<=cur.fetchone()[0]:
            raise CaseConflict('rights validity expired')
        cur.execute("""SELECT 1 FROM mobster_rights_reference WHERE content_id=%s AND territory=%s
                     AND state IN ('approved','pending')""",(content_id,territory))
        if cur.fetchone():raise CaseConflict('reference already registered')
        cur.execute("""INSERT INTO mobster_rights_reference(reference_id,content_id,declaration_id,source_sha256,
          source_version,media_type,territory,valid_from,valid_until,proof_sha256)
          VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING """+_COLUMNS,
          (identifier,content_id,declaration_id,digest,version,media,territory,valid_from,valid_until,proof_digest))
        row=cur.fetchone()
        _event(cur,admission,identifier,1,'register')
    return _project(row,True)


def change(connection,admission,identifier,*,expected,action):
    with connection.cursor() as cur:
        _event_ready(cur)
        cur.execute("SELECT "+_COLUMNS+",source_sha256,source_version FROM mobster_rights_reference WHERE reference_id=%s FOR UPDATE",(identifier,))
        row=cur.fetchone()
        if row is None:raise CaseUnavailable('reference unavailable')
        if row[8]!=expected or row[7]=='retired':raise CaseConflict('stale reference revision')
        if action=='approve':
            if row[7]!='pending':raise CaseConflict('reference is not pending')
            media,digest,version,_=_asset(cur,admission,row[1],row[2])
            if (media,digest,version)!=(row[3],row[10],row[11]):raise CaseConflict('verified reference changed')
            cur.execute("SELECT (clock_timestamp() AT TIME ZONE 'UTC')::date")
            if row[6]<=cur.fetchone()[0]:raise CaseConflict('rights validity expired')
            cur.execute("SELECT 1 FROM mobster_rights_reference WHERE source_sha256=%s AND territory=%s AND state='approved'",(digest,row[4]))
            if cur.fetchone():raise CaseConflict('duplicate approved reference')
            state='approved'
        elif action=='retire':
            state='retired'
        else:raise ValueError('invalid reference action')
        cur.execute("""UPDATE mobster_rights_reference SET state=%s,revision=revision+1,updated_at=clock_timestamp()
                    WHERE reference_id=%s AND revision=%s RETURNING """+_COLUMNS,(state,identifier,expected))
        result=cur.fetchone()
        if result is None:raise CaseConflict('reference changed')
        _event(cur,admission,identifier,expected+1,action)
    return _project(result,True)


def list_references(connection,*,state,limit,cursor):
    if state not in _STATES or type(limit) is not int or not 1<=limit<=50:raise ValueError('invalid reference query')
    query="SELECT "+_COLUMNS+" FROM mobster_rights_reference WHERE state=%s"
    args=[state]
    if cursor is not None:query+=" AND reference_id>%s";args.append(cursor)
    args.append(limit+1)
    with connection.cursor() as cur:
        cur.execute(query+" ORDER BY reference_id LIMIT %s",tuple(args))
        rows=cur.fetchall()
    return {'items':[_project(row) for row in rows[:limit]],
            'nextCursor':str(rows[limit-1][0]) if len(rows)>limit else None}


def detail(connection,identifier):
    with connection.cursor() as cur:
        cur.execute("SELECT "+_COLUMNS+" FROM mobster_rights_reference WHERE reference_id=%s",(identifier,))
        row=cur.fetchone()
    return _project(row,True) if row else None


def matches(connection,admission,identifier,*,limit,cursor):
    if type(limit) is not int or not 1<=limit<=50:raise ValueError('invalid match limit')
    with connection.cursor() as cur:
        cur.execute("""SELECT content_id,declaration_id,source_sha256,source_version,media_type,state,valid_from,valid_until
                     FROM mobster_rights_reference WHERE reference_id=%s FOR SHARE""",(identifier,))
        ref=cur.fetchone()
        if ref is None:raise CaseUnavailable('reference unavailable')
        cur.execute("SELECT (clock_timestamp() AT TIME ZONE 'UTC')::date")
        now=cur.fetchone()[0]
        if ref[5]!='approved' or not ref[6]<=now<ref[7]:
            raise CaseConflict('reference not within approved validity')
        media,digest,version,creator=_asset(cur,admission,ref[0],ref[1],lock=False)
        if (media,digest,version)!=(ref[4],ref[2],ref[3]):
            raise CaseConflict('verified reference changed')
        query="""SELECT ci.content_id,ci.media_type,ci.created_at FROM fluxhub_upload_session u
                 JOIN content_item ci ON ci.content_id=u.content_id AND ci.creator_account_id=u.creator_account_id
                 JOIN fluxhub_account a ON a.account_id=ci.creator_account_id AND a.account_status='active'
                 WHERE u.state='verified' AND u.verified_sha256=%s AND u.object_version LIKE 'sha256:'||u.verified_sha256||':%%'
                   AND u.creator_account_id<>%s AND ci.creator_account_id<>%s AND ci.content_id<>%s
                   AND ci.source_type='catalogue_asset' AND ci.media_type=%s AND ci.visibility='public' AND ci.publication_state='published'
                   AND ci.moderation_state='approved' AND ci.rights_state='cleared' AND ci.safety_state='clean' AND ci.availability_state='available'
                   AND (SELECT s.verdict FROM content_safety_assessment s WHERE s.content_id=ci.content_id AND s.sha256=u.verified_sha256 ORDER BY s.scanned_at DESC,s.assessment_id DESC LIMIT 1)='clean'
                   AND ci.deleted_at IS NULL AND ci.post_job IS NULL
                   AND NOT EXISTS(SELECT 1 FROM mobster_account_privacy p WHERE p.account_id=ci.creator_account_id AND p.account_mode='private')"""
        args=[digest,creator,admission.account_id,ref[0],media]
        if cursor is not None:query+=" AND ci.content_id>%s";args.append(cursor)
        args.append(limit+1)
        cur.execute(query+" ORDER BY ci.content_id LIMIT %s",tuple(args))
        rows=cur.fetchall()
    return {'referenceId':str(identifier),'status':'candidate_only','algorithm':'verified-sha256-exact',
            'items':[{'contentId':str(row[0]),'mediaType':row[1],'createdAt':row[2].isoformat(),
                      'status':'candidate_only'} for row in rows[:limit]],
            'nextCursor':str(rows[limit-1][0]) if len(rows)>limit else None}
