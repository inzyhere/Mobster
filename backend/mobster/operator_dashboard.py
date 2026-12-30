"""Scoped read-only operator projections; no generic SQL or evidence browsing.

Call only after independent signed operator session admission, in the same
transaction as audit. Public case metadata is deliberately narrower than old
reviewer endpoints. No reporter identity, body, title, file URL, private
message, storage key, or expired live media is returned. RLS is not bypassed.
"""
from __future__ import annotations

import base64
import datetime as dt
import json
import re
import uuid

_CAP=1000
_STATES=frozenset({'pending','dismissed','removed'})
# Static SQL only. Each probe reads at most CAP+1 eligible rows. Unknown
# means the source was unavailable, never an invented zero.
_PROBES={
    'contentReports':"SELECT 1 FROM mobster_content_report WHERE state='pending' LIMIT 1001",
    'liveChatReports':"SELECT 1 FROM native_live_chat_report WHERE state='pending' LIMIT 1001",
    # Separate aggregate-only lanes; these are not included in the native
    # public content case reviewer. Story reports have no adjudication state,
    # so report retained rows, not an invented pending count.
    'externalCommentReports':"""SELECT 1 FROM mobster_content_report r
        JOIN mobster_discussion_target t ON t.target_id=r.post_id
        WHERE r.state='pending' AND r.comment_id IS NOT NULL
          AND t.native_content_id IS NULL LIMIT 1001""",
    'retainedStoryReports':"SELECT 1 FROM mobster_story_report LIMIT 1001",
    'liveChatPendingMessages':"SELECT 1 FROM native_live_chat_message WHERE state='pending' LIMIT 1001",

    'safetyBacklog':"""SELECT 1 FROM content_item WHERE source_type='catalogue_asset' AND deleted_at IS NULL
                AND publication_state='draft' AND safety_state IN ('pending','failed','quarantined','stale') LIMIT 1001""",
    'uploadJobs':"SELECT 1 FROM fluxhub_upload_outbox WHERE state IN ('pending','failed') LIMIT 1001",
    'expiredWorkerLeases':"SELECT 1 FROM fluxhub_upload_outbox WHERE state='processing' AND lease_until<clock_timestamp() LIMIT 1001",
}
_CASES="""SELECT r.report_id,r.post_id,r.comment_id,r.reason,r.state,r.created_at,
    COALESCE(k.revision,0),COALESCE(k.priority,'normal'),
    COALESCE(k.triage_state,CASE WHEN r.state='pending' THEN 'open' ELSE 'closed' END),
    ci.media_type,ci.publication_state,ci.moderation_state,ci.safety_state,ci.rights_state,
    c.state
    FROM mobster_content_report r
    JOIN content_item ci ON ci.content_id=r.post_id
    LEFT JOIN mobster_post_comment c ON c.comment_id=r.comment_id AND c.post_id=r.post_id
    LEFT JOIN mobster_operator_case k ON k.case_id=r.report_id
    WHERE r.reporter_id<>%s AND ci.creator_account_id<>%s
      AND (r.comment_id IS NULL OR (c.author_id IS NOT NULL AND c.author_id<>%s))
      AND ci.visibility='public' AND ci.deleted_at IS NULL
      AND NOT EXISTS(SELECT 1 FROM mobster_account_privacy p
                   WHERE p.account_id=ci.creator_account_id AND p.account_mode='private')
      AND (c.author_id IS NULL OR NOT EXISTS(SELECT 1 FROM mobster_account_privacy p
                   WHERE p.account_id=c.author_id AND p.account_mode='private'))
"""


def _timestamp(value):
    return value.astimezone(dt.timezone.utc).isoformat(timespec='microseconds')


def _cursor(created,case_id):
    raw=json.dumps([_timestamp(created),str(case_id)],separators=(',',':')).encode('ascii')
    return base64.urlsafe_b64encode(raw).rstrip(b'=').decode('ascii')


def _parse_cursor(value):
    if value is None:
        return None
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{10,160}',value):
        raise ValueError('invalid case cursor')
    try:
        raw=base64.urlsafe_b64decode(value+'='*((-len(value))%4))
        stamp,identifier=json.loads(raw.decode('ascii'))
        if not isinstance(stamp,str) or not isinstance(identifier,str):
            raise ValueError()
        created=dt.datetime.fromisoformat(stamp)
        case_id=uuid.UUID(identifier)
        if created.tzinfo is None or _cursor(created,case_id)!=value:
            raise ValueError()
        return created,case_id
    except (TypeError,ValueError,UnicodeError,OverflowError):
        raise ValueError('invalid case cursor') from None


def case_query(query):
    """Allowlisted exact ASCII query grammar; never accept encoded ambiguity."""
    if not isinstance(query,str) or len(query)>256:
        raise ValueError('invalid case query')
    fields={}
    if query:
        for pair in query.split('&'):
            if not re.fullmatch(r'(state|limit|cursor)=[A-Za-z0-9_-]+',pair):
                raise ValueError('invalid case query')
            key,value=pair.split('=',1)
            if key in fields:
                raise ValueError('duplicate case filter')
            fields[key]=value
    state=fields.get('state','pending')
    if state not in _STATES:
        raise ValueError('invalid case state')
    limit=fields.get('limit','25')
    if not re.fullmatch(r'[1-9][0-9]?',limit) or not 1<=int(limit)<=50:
        raise ValueError('invalid case page size')
    return {'state':state,'limit':int(limit),'cursor':_parse_cursor(fields.get('cursor'))}


def _project(row,detail=False):
    item={'caseId':str(row[0]),'subjectKind':'comment' if row[2] else 'content',
          'reason':row[3],'reportState':row[4],'createdAt':_timestamp(row[5]),
          'revision':row[6],'priority':row[7],'triageState':row[8],
          'mediaType':row[9],'publicationState':row[10],'moderationState':row[11],
          'safetyState':row[12],'rightsState':row[13],'commentState':row[14]}
    if detail:
        # Only subject identifiers from the specific reported target.
        item.update(contentId=str(row[1]),commentId=str(row[2]) if row[2] else None,
                    evidenceAvailable=False)
    return item


def list_cases(connection,admission,*,state,limit,cursor):
    if state not in _STATES or type(limit) is not int or not 1<=limit<=50:
        raise ValueError('invalid case filter')
    owner=admission.account_id
    sql=_CASES+" AND r.state=%s"
    args=[owner,owner,owner,state]
    if cursor is not None:
        sql+=" AND (r.created_at,r.report_id)>(%s,%s)"
        args.extend(cursor)
    sql+=" ORDER BY r.created_at,r.report_id LIMIT %s"
    args.append(limit+1)
    with connection.cursor() as cur:
        cur.execute(sql,tuple(args))
        rows=cur.fetchall()
    return {'items':[_project(row) for row in rows[:limit]],
            'nextCursor':_cursor(rows[limit-1][5],rows[limit-1][0]) if len(rows)>limit else None,
            'scope':'reported_public_content_only'}


def case_detail(connection,admission,case_id):
    owner=admission.account_id
    with connection.cursor() as cur:
        cur.execute(_CASES+" AND r.report_id=%s",(owner,owner,owner,case_id))
        row=cur.fetchone()
    return _project(row,True) if row else None


def _sample(connection,probe):
    try:
        # Savepoint ensures a missing optional source/timeout does not abort
        # the admission+audit transaction. No external calls or live quota use.
        with connection.transaction(), connection.cursor() as cur:
            cur.execute("SELECT current_setting('statement_timeout')")
            original=cur.fetchone()[0]
            cur.execute("SET LOCAL statement_timeout='1000ms'")
            cur.execute("SELECT count(*) FROM ("+probe+") bounded")
            count=cur.fetchone()[0]
            cur.execute("SELECT set_config('statement_timeout',%s,true)",(original,))
        return {'value':min(count,_CAP),'atLeast':count>_CAP,'status':'observed'}
    except Exception:
        return {'value':None,'atLeast':False,'status':'unknown'}


def overview(connection):
    with connection.cursor() as cur:
        cur.execute("SELECT clock_timestamp()")
        stamp=_timestamp(cur.fetchone()[0])
    return {'observedAt':stamp,'scope':'bounded_database_probes',
            'metrics':{name:_sample(connection,probe) for name,probe in _PROBES.items()},
            'databaseTransferQuota':{'value':None,'status':'unknown'},
            'serviceAvailability':{'value':None,'status':'unknown'}}


def health(connection):
    with connection.cursor() as cur:
        cur.execute("SELECT clock_timestamp()")
        stamp=_timestamp(cur.fetchone()[0])
    return {'observedAt':stamp,'database':'reachable','operatorSession':'verified',
            'workerAvailability':'unknown','storageAvailability':'unknown','providerQuota':'unknown'}
