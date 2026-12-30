"""Owner-only case triage, verified text evidence and reversible moderation.

Only trusted operator HTTP handlers may call these after signed admission;
evidence and decisions require an exact one-use step-up receipt. Call mutations
in a savepoint so known conflicts commit spent admission/receipt and denied
audit without partial writes. No generic SQL, permanent deletions or media
retrieval. Report/author privacy and independent reviewer checks remain.
"""
from __future__ import annotations

import hashlib
import uuid
from dataclasses import dataclass


_PRIORITIES={'normal','high','urgent'}
_POLICIES={'spam','harassment','sexual_content','violence','rights','other'}


class CaseConflict(ValueError):
    pass


class CaseUnavailable(ValueError):
    pass


def revision(value):
    if type(value) is not int or not 0<=value<2**63-1:
        raise ValueError('invalid revision')
    return value


def triage_input(data):
    if not isinstance(data,dict) or set(data)!={'expectedRevision','priority','triageState'}:
        raise ValueError('invalid triage')
    if data['priority'] not in ('normal','high','urgent') or data['triageState'] not in ('open','in_review'):
        raise ValueError('invalid triage')
    return {'expected':revision(data['expectedRevision']),'priority':data['priority'],'triage_state':data['triageState']}


def evidence_input(data):
    if not isinstance(data,dict) or set(data)!={'expectedRevision','purpose'} or data['purpose']!='review_reported_text':
        raise ValueError('invalid evidence purpose')
    return {'expected':revision(data['expectedRevision'])}


def decision_input(data):
    if not isinstance(data,dict) or set(data)!={'expectedRevision','action','policyCode'}:
        raise ValueError('invalid decision')
    if data['action'] not in ('hold','release','dismiss') or data['policyCode'] not in ('spam','harassment','sexual_content','violence','rights','other'):
        raise ValueError('invalid decision')
    return {'expected':revision(data['expectedRevision']),'action':data['action'],'policy':data['policyCode']}


@dataclass(frozen=True)
class LockedCase:
    case_id:uuid.UUID
    content_id:uuid.UUID
    comment_id:uuid.UUID|None
    subject:uuid.UUID
    report_state:str
    source_type:str
    media_type:str
    publication_state:str
    moderation_state:str
    safety_state:str
    rights_state:str
    availability_state:str
    updated_at:object
    comment_state:str|None
    revision:int
    priority:str
    triage_state:str


def _lock_case(cur,admission,case_id,expected):
    owner=admission.account_id
    cur.execute("""SELECT r.report_id,r.post_id,r.comment_id,COALESCE(c.author_id,ci.creator_account_id),
      r.state,ci.source_type,ci.media_type,ci.publication_state,ci.moderation_state,ci.safety_state,ci.rights_state,
      ci.availability_state,ci.updated_at,c.state,COALESCE(k.revision,0),COALESCE(k.priority,'normal'),
      COALESCE(k.triage_state,CASE WHEN r.state='pending' THEN 'open' ELSE 'closed' END)
      FROM mobster_content_report r JOIN content_item ci ON ci.content_id=r.post_id
      LEFT JOIN mobster_post_comment c ON c.comment_id=r.comment_id AND c.post_id=r.post_id
      LEFT JOIN mobster_operator_case k ON k.case_id=r.report_id
      WHERE r.report_id=%s AND r.reporter_id<>%s AND ci.creator_account_id<>%s
        AND (r.comment_id IS NULL OR (c.author_id IS NOT NULL AND c.author_id<>%s))
        AND ci.visibility='public' AND ci.deleted_at IS NULL
        AND NOT EXISTS(SELECT 1 FROM mobster_account_privacy p WHERE p.account_id=ci.creator_account_id AND p.account_mode='private')
        AND (c.author_id IS NULL OR NOT EXISTS(SELECT 1 FROM mobster_account_privacy p WHERE p.account_id=c.author_id AND p.account_mode='private'))
      FOR UPDATE OF r,ci""",(case_id,owner,owner,owner))
    row=cur.fetchone()
    if row is None:
        raise CaseUnavailable('case unavailable')
    case=LockedCase(*row)
    if case.revision!=expected:
        raise CaseConflict('stale case revision')
    if case.comment_id is not None:
        cur.execute("""SELECT state FROM mobster_post_comment WHERE comment_id=%s AND post_id=%s
                      AND author_id=%s FOR UPDATE""",(case.comment_id,case.content_id,case.subject))
        if cur.fetchone()!=(case.comment_state,):
            raise CaseConflict('reported comment changed')
    return case


def _advance(cur,case,priority,triage_state):
    current=case.revision+1
    if case.revision==0:
        cur.execute("""INSERT INTO mobster_operator_case(case_id,revision,priority,triage_state)
                       VALUES (%s,%s,%s,%s)""",(case.case_id,current,priority,triage_state))
    else:
        cur.execute("""UPDATE mobster_operator_case SET revision=%s,priority=%s,triage_state=%s,updated_at=clock_timestamp()
                       WHERE case_id=%s AND revision=%s""",(current,priority,triage_state,case.case_id,case.revision))
        if cur.rowcount!=1:
            raise CaseConflict('case revision changed')
    return current


def triage(connection,admission,case_id,*,expected,priority,triage_state):
    with connection.cursor() as cur:
        case=_lock_case(cur,admission,case_id,expected)
        if case.report_state!='pending':
            raise CaseConflict('report already resolved')
        next_revision=_advance(cur,case,priority,triage_state)
    return {'caseId':str(case.case_id),'revision':next_revision,'priority':priority,'triageState':triage_state}


def _text(cur,case):
    # Explicitly exclude media and private evidence; no unsigned media access.
    if (case.safety_state not in ('clean','unscanned') or case.publication_state!='published' or case.moderation_state not in ('approved','limited')
        or case.rights_state not in ('pending','cleared') or case.availability_state!='available'):
        raise CaseConflict('verified public text unavailable')
    if case.comment_id is not None:
        cur.execute("""SELECT body FROM mobster_post_comment WHERE comment_id=%s AND post_id=%s AND author_id=%s
                AND state IN ('approved','pending') AND attachment_content_id IS NULL AND gallery_attachment_id IS NULL
                AND external_gif_provider IS NULL AND external_gif_key IS NULL""",(case.comment_id,case.content_id,case.subject))
    elif case.source_type=='social_post' and case.media_type=='text':
        cur.execute("""SELECT body_text FROM social_post WHERE post_id=%s AND creator_account_id=%s
                AND post_type='text' AND visibility='public' AND publication_state='published'
                AND attachment_content_id IS NULL AND COALESCE(cardinality(extra_image_ids),0)=0""",(case.content_id,case.subject))
    else:
        raise CaseConflict('media evidence review not available on this route')
    row=cur.fetchone()
    if not row or not isinstance(row[0],str) or not 1<=len(row[0])<=10000:
        raise CaseConflict('verified public text unavailable')
    return row[0]


def _digest(text):
    return hashlib.sha256(text.encode('utf-8')).digest()


def evidence(connection,admission,case_id,*,expected):
    with connection.cursor() as cur:
        case=_lock_case(cur,admission,case_id,expected)
        if case.report_state!='pending':
            raise CaseConflict('report already resolved')
        text=_text(cur,case)
        cur.execute("""INSERT INTO mobster_operator_evidence_review(case_id,session_id,revision,text_digest,expires_at)
              VALUES (%s,%s,%s,%s,clock_timestamp()+interval '5 minutes')
              ON CONFLICT(case_id,session_id,revision) DO UPDATE SET text_digest=excluded.text_digest,
                reviewed_at=clock_timestamp(),expires_at=excluded.expires_at""",
             (case.case_id,admission.session_id,case.revision,_digest(text)))
    return {'caseId':str(case.case_id),'revision':case.revision,'text':text,'kind':'reported_public_text','reviewValidForSeconds':300}


def _reviewed(cur,case,admission):
    if case.comment_id is None and case.source_type=='catalogue_asset' and case.media_type in ('image','audio','video'):
        from .operator_media import reviewed_digest
        return reviewed_digest(cur,case,admission),'media'
    text=_text(cur,case)
    digest=_digest(text)
    cur.execute("""SELECT 1 FROM mobster_operator_evidence_review WHERE case_id=%s AND session_id=%s
                   AND revision=%s AND text_digest=%s AND expires_at>clock_timestamp()""",
                (case.case_id,admission.session_id,case.revision,digest))
    if cur.fetchone() is None:
        raise CaseConflict('fresh current text evidence review required')
    return digest,'text'


def _active_hold(cur,case):
    cur.execute("""SELECT hold_id,case_id,text_digest,applied_updated_at,policy_code,evidence_kind FROM mobster_operator_hold
          WHERE content_id=%s AND comment_id IS NOT DISTINCT FROM %s AND released_at IS NULL FOR UPDATE""",
          (case.content_id,case.comment_id))
    return cur.fetchone()


def _decision_ready(cur):
    # Separate immutable table: no mutable grants or elevated runtime role.
    cur.execute("""WITH target AS (SELECT oid,relowner FROM pg_catalog.pg_class
      WHERE oid=pg_catalog.to_regclass('mobster_operator_case_decision') AND relkind='r' AND relpersistence='p'),
      roles AS (SELECT oid,rolsuper,rolcreaterole,rolbypassrls FROM pg_catalog.pg_roles
      WHERE rolname IN(current_user,session_user) OR pg_catalog.pg_has_role(current_user,oid,'MEMBER')
        OR pg_catalog.pg_has_role(session_user,oid,'MEMBER'))
      SELECT EXISTS(SELECT 1 FROM target WHERE pg_catalog.has_table_privilege(current_user,target.oid,'INSERT')
      AND NOT EXISTS(SELECT 1 FROM roles WHERE rolsuper OR rolcreaterole OR rolbypassrls
        OR pg_catalog.pg_has_role(roles.oid,target.relowner,'MEMBER')
        OR pg_catalog.has_table_privilege(roles.oid,target.oid,'UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
        OR pg_catalog.has_any_column_privilege(roles.oid,target.oid,'UPDATE,REFERENCES')))""")
    return cur.fetchone()==(True,)


def decide(connection,admission,case_id,*,expected,action,policy):
    with connection.cursor() as cur:
        if not _decision_ready(cur):
            raise RuntimeError('immutable decision audit unavailable')
        case=_lock_case(cur,admission,case_id,expected)
        existing=_active_hold(cur,case)
        if action=='hold':
            if case.report_state!='pending' or existing:
                raise CaseConflict('report resolved or subject already held')
            digest,evidence_kind=_reviewed(cur,case,admission)
            if case.comment_id is not None:
                if case.comment_state!='approved':
                    raise CaseConflict('comment not currently approved')
                cur.execute("UPDATE mobster_post_comment SET state='pending' WHERE comment_id=%s AND state='approved'",(case.comment_id,))
                if cur.rowcount!=1: raise CaseConflict('comment changed')
                applied=None
            else:
                if case.moderation_state!='approved':
                    raise CaseConflict('content has another moderation restriction')
                cur.execute("""UPDATE content_item SET moderation_state='limited',updated_at=clock_timestamp()
                     WHERE content_id=%s AND moderation_state='approved' RETURNING updated_at""",(case.content_id,))
                row=cur.fetchone()
                if not row: raise CaseConflict('content changed')
                applied=row[0]
            next_revision=_advance(cur,case,case.priority,'in_review')
            cur.execute("""INSERT INTO mobster_operator_hold(hold_id,case_id,content_id,comment_id,text_digest,applied_updated_at,policy_code,evidence_kind)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",(uuid.uuid4(),case.case_id,case.content_id,case.comment_id,digest,applied,policy,evidence_kind))
            effect='held'
        elif action=='release':
            if not existing or existing[1]!=case.case_id or existing[4]!=policy:
                raise CaseConflict('no matching active hold for this case and policy')
            # If another restriction/withdrawal/edit appeared, release only the
            # operator hold and leave the current state unchanged. Never
            # override rights, safety, author withdrawal, or another policy.
            restore=False
            if case.report_state=='pending' and case.rights_state in ('pending','cleared') and case.safety_state in ('clean','unscanned') and case.availability_state=='available':
                try:
                    if existing[5]=='media':
                        from .operator_media import snapshot
                        restore=snapshot(cur,case).digest==bytes(existing[2])
                    elif existing[5]=='text':
                        restore=_digest(_text(cur,case))==bytes(existing[2])
                except CaseConflict:
                    restore=False
                if case.comment_id is None:
                    restore=restore and case.moderation_state=='limited' and case.updated_at==existing[3]
                else:
                    restore=restore and case.comment_state=='pending' and case.moderation_state=='approved'
            cur.execute("UPDATE mobster_operator_hold SET released_at=clock_timestamp() WHERE hold_id=%s AND released_at IS NULL",(existing[0],))
            if cur.rowcount!=1: raise CaseConflict('hold changed')
            if restore:
                if case.comment_id is not None:
                    cur.execute("UPDATE mobster_post_comment SET state='approved' WHERE comment_id=%s AND state='pending'",(case.comment_id,))
                else:
                    cur.execute("UPDATE content_item SET moderation_state='approved',updated_at=clock_timestamp() WHERE content_id=%s AND moderation_state='limited' AND updated_at=%s",(case.content_id,existing[3]))
                if cur.rowcount!=1: raise CaseConflict('subject changed')
            effect='restored' if restore else 'released_not_restored'
            next_revision=_advance(cur,case,case.priority,'in_review' if case.report_state=='pending' else 'closed')
        elif action=='dismiss':
            if case.report_state!='pending' or existing:
                raise CaseConflict('release hold before resolving report')
            _reviewed(cur,case,admission)
            cur.execute("""UPDATE mobster_content_report SET state='dismissed',reviewer_id=%s,reviewed_at=clock_timestamp()
                        WHERE report_id=%s AND state='pending'""",(admission.account_id,case.case_id))
            if cur.rowcount!=1: raise CaseConflict('report changed')
            next_revision=_advance(cur,case,case.priority,'closed')
            effect='dismissed'
        else:
            raise ValueError('invalid decision')
        decision_id=uuid.uuid4()
        cur.execute("""INSERT INTO mobster_operator_case_decision(decision_id,case_id,revision,actor_id,session_id,action,policy_code,effect)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (decision_id,case.case_id,next_revision,admission.account_id,admission.session_id,action,policy,effect))
        notice=None
        if action in ('hold','release'):
            notice=uuid.uuid4()
            cur.execute("""INSERT INTO mobster_moderation_notice(notice_id,recipient_id,decision_id,subject_kind,subject_id,action,policy_code,effect)
                         VALUES (%s,%s,%s,%s,%s,%s,%s,%s)""",
                    (notice,case.subject,decision_id,'comment' if case.comment_id else 'content',
                     case.comment_id or case.content_id,action,policy,effect))
            cur.execute("INSERT INTO mobster_moderation_notice_outbox(notice_id) VALUES (%s)",(notice,))
    return {'caseId':str(case.case_id),'revision':next_revision,'decisionId':str(decision_id),
            'effect':effect,'noticeQueued':notice is not None}
