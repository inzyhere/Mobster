"""Exact signed rights candidate triage, not a copyright decision."""
import os
from .operator_cases import CaseConflict,CaseUnavailable,revision

REASONS={
    'needs_rights_evidence':{'license_scope_unknown','ownership_conflict','documentary_evidence_needed'},
    'reviewed_no_action':{'authorized_use','insufficient_evidence','no_action_needed'},
}

def configured():
    return os.getenv('MOBSTER_OPERATOR_RIGHTS_CANDIDATE_READY','false').lower()=='true'

def action_input(data):
    if not isinstance(data,dict) or set(data)!={'expectedRevision','expectedReferenceRevision','action','reasonCode'} or data['action'] not in REASONS or data['reasonCode'] not in REASONS[data['action']]:
        raise ValueError('invalid candidate review')
    revision(data['expectedRevision'])
    if not revision(data['expectedReferenceRevision']):
        raise ValueError('invalid reference revision')

def _result(connection,sql,args):
    with connection.cursor() as cur:
        cur.execute(sql,args)
        row=cur.fetchone()
    data=row[0] if row else None
    if data is None:raise CaseUnavailable('candidate unavailable')
    if data.get('conflict'):raise CaseConflict('candidate or reference changed')
    return data

def detail(connection,admission,reference,candidate):
    return _result(connection,"SELECT mobster_operator_candidate_detail(%s,%s,%s,%s)",
        (admission.session_id,admission.access_digest,reference,candidate))

def review(connection,admission,reference,candidate,raw):
    return _result(connection,"SELECT mobster_operator_candidate_review_write(%s,%s,%s,%s,%s)",
        (admission.session_id,admission.access_digest,reference,candidate,raw))
