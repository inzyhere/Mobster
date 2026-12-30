"""Narrow operator appeal definer calls with exact signed admission.

The database functions enforce the same transaction's consumed request and
step-up receipt. No recipient viewer spoof, generic SQL, private inbox scan or
automatic self-restore. Overturn uses the existing conservative release
service in the same savepoint, then verifies its exact immutable decision.
"""
from __future__ import annotations
import re
import uuid
from .operator_cases import CaseConflict,CaseUnavailable,revision,decide as case_decide

_STATES={'submitted','under_review','upheld','overturned','withdrawn'}


def query_input(query):
    if not isinstance(query,str) or len(query)>160:
        raise ValueError('invalid appeal query')
    m=re.fullmatch(r'state=(submitted|under_review|upheld|overturned|withdrawn)&limit=([1-9][0-9]?)(?:&cursor=([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}))?',query)
    if not m or not 1<=int(m.group(2))<=50:
        raise ValueError('canonical appeal page required')
    return {'state':m.group(1),'limit':int(m.group(2)),'cursor':uuid.UUID(m.group(3)) if m.group(3) else None}


def evidence_input(data):
    if not isinstance(data,dict) or set(data)!={'expectedRevision','purpose'} or data['purpose']!='review_appeal_statement':
        raise ValueError('invalid appeal evidence')
    if revision(data['expectedRevision'])<1:raise ValueError('invalid appeal revision')


def decision_input(data):
    if not isinstance(data,dict) or set(data)!={'expectedRevision','expectedCaseRevision','action','reasonCode'}:
        raise ValueError('invalid appeal decision')
    if revision(data['expectedRevision'])<1:raise ValueError('invalid appeal revision')
    if data['expectedCaseRevision'] is not None:revision(data['expectedCaseRevision'])
    action,reason=data['action'],data['reasonCode']
    if not ((action=='uphold' and reason in ('policy_upheld','evidence_upheld','rights_not_confirmed')) or
            (action=='overturn' and reason in ('mistake_confirmed','insufficient_evidence','rights_confirmed','scope_unavailable'))):
        raise ValueError('invalid appeal decision rationale')


def _identity(admission):
    return admission.session_id,admission.access_digest


def _result(cur):
    row=cur.fetchone()
    result=row[0] if row else None
    if result is None:raise CaseUnavailable('appeal unavailable')
    if not isinstance(result,dict):raise RuntimeError('invalid scoped appeal result')
    if result.get('conflict') is True:raise CaseConflict('appeal or case changed, or review expired')
    return result


def list_appeals(connection,admission,*,state,limit,cursor):
    if state not in _STATES or type(limit) is not int or not 1<=limit<=50:raise ValueError('invalid appeal filter')
    with connection.cursor() as cur:
        cur.execute("SELECT * FROM mobster_operator_appeal_page(%s,%s,%s,%s,%s)",(*_identity(admission),state,limit,cursor))
        rows=[r[0] for r in cur.fetchall()]
    return {'items':rows[:limit],'nextCursor':rows[limit-1]['appealId'] if len(rows)>limit else None}


def detail(connection,admission,appeal_id):
    with connection.cursor() as cur:
        cur.execute("SELECT mobster_operator_appeal_detail(%s,%s,%s)",(*_identity(admission),appeal_id))
        row=cur.fetchone()
    return row[0] if row else None


def evidence(connection,admission,appeal_id,raw):
    with connection.cursor() as cur:
        cur.execute("SELECT mobster_operator_appeal_evidence(%s,%s,%s,%s)",(*_identity(admission),appeal_id,raw))
        return _result(cur)


def decide(connection,admission,appeal_id,raw,data):
    # Raw JSON bytes are the signature/step-up binding; SQL independently checks
    # exact action and revision/statement digest. A release is only on the
    # prepared case/held policy, never an arbitrary subject from the caller.
    with connection.cursor() as cur:
        cur.execute("SELECT mobster_operator_appeal_prepare(%s,%s,%s,%s)",(*_identity(admission),appeal_id,raw))
        prepared=_result(cur)
    release=None
    if data['action']=='overturn' and prepared['activeHold']:
        if prepared['caseRevision'] is None:raise CaseConflict('case unavailable for safe release')
        decision=case_decide(connection,admission,uuid.UUID(prepared['caseId']),expected=prepared['caseRevision'],
                             action='release',policy=prepared['policyCode'])
        release=uuid.UUID(decision['decisionId'])
    with connection.cursor() as cur:
        cur.execute("SELECT mobster_operator_appeal_finish(%s,%s,%s,%s,%s)",(*_identity(admission),appeal_id,raw,release))
        return _result(cur)
