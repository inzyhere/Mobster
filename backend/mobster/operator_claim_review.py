"""Signed, scoped first-party claim triage, with statement proof and no takedown."""
import os
import re
import uuid
from .operator_cases import CaseUnavailable,CaseConflict,revision

REASONS={
 'needs_documentation':{'document_digest_only','ownership_scope_unverified','license_scope_unverified'},
 'reviewed_no_action':{'insufficient_evidence','possible_authorized_use','no_action_needed'},
 'refer_to_policy_review':{'human_policy_review_required'}
}

def configured():
    return os.getenv('MOBSTER_OPERATOR_CLAIM_REVIEW_READY','false').lower()=='true'

def query(raw):
    if raw=='':return None
    m=re.fullmatch(r'after=([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})',raw)
    if not m:raise ValueError('invalid cursor')
    return uuid.UUID(m.group(1))

def action_input(data,operation):
    if not isinstance(data,dict):raise ValueError('invalid claim review')
    if operation=='rights_claim_evidence':
        if set(data)!={'expectedClaimRevision','expectedReviewRevision','purpose'} or data['purpose']!='review_claim_statement':
            raise ValueError('invalid evidence purpose')
    elif operation=='rights_claim_decision':
        if set(data)!={'expectedClaimRevision','expectedReviewRevision','action','reasonCode'} or data['action'] not in REASONS or data['reasonCode'] not in REASONS[data['action']]:
            raise ValueError('invalid claim review')
    else:raise ValueError('invalid operation')
    if not revision(data['expectedClaimRevision']):raise ValueError('invalid claim revision')
    revision(data['expectedReviewRevision'])

def _result(db,sql,args):
    with db.cursor() as c:
        c.execute(sql,args)
        row=c.fetchone()
    result=row[0] if row else None
    if result is None:raise CaseUnavailable('claim unavailable')
    if result.get('conflict'):raise CaseConflict('claim or review changed')
    return result

def page(db,admission,after):
    return _result(db,'SELECT mobster_operator_claim_list(%s,%s,%s)',(admission.session_id,admission.access_digest,after))

def detail(db,admission,claim_id):
    return _result(db,'SELECT mobster_operator_claim_detail(%s,%s,%s)',(admission.session_id,admission.access_digest,claim_id))

def evidence(db,admission,claim_id,raw):
    return _result(db,'SELECT mobster_operator_claim_evidence(%s,%s,%s,%s)',(admission.session_id,admission.access_digest,claim_id,raw))

def decide(db,admission,claim_id,raw):
    return _result(db,'SELECT mobster_operator_claim_decide(%s,%s,%s,%s)',(admission.session_id,admission.access_digest,claim_id,raw))
