"""Exact signed account lookup/security action. SQL definer enforces admission.

Only target username and coarse security state, no contacts, credentials,
session identifiers, private content or impersonation. Actions are reversible
sign-out only; no account status/privacy/credential reset or generic SQL.
"""
import os
import re
import uuid
from .operator_cases import CaseConflict,CaseUnavailable,revision

def configured():
    return os.getenv('MOBSTER_OPERATOR_ACCOUNT_SECURITY_READY','false').lower()=='true'

def query_input(query):
    match=re.fullmatch(r'username=([a-z0-9_]{3,32})',query) if isinstance(query,str) else None
    if not match:raise ValueError('canonical username required')
    return match.group(1)

def action_input(data):
    if not isinstance(data,dict) or set(data)!={'expectedRevision','reasonCode','action'} or data['action']!='revoke_consumer_sessions' or data['reasonCode'] not in ('reported_compromise','account_owner_request','credential_risk'):
        raise ValueError('invalid account security action')
    revision(data['expectedRevision'])

def _result(db,sql,args):
    with db.cursor() as cur:
        cur.execute(sql,args)
        row=cur.fetchone()
    data=row[0] if row else None
    if data is None:raise CaseUnavailable('account unavailable')
    if data.get('conflict'):raise CaseConflict('account security state changed or action bound exceeded')
    return data

def lookup(db,admission,username):
    return _result(db,'SELECT mobster_operator_account_lookup(%s,%s,%s)',(admission.session_id,admission.access_digest,username))

def detail(db,admission,account_id):
    return _result(db,'SELECT mobster_operator_account_detail(%s,%s,%s)',(admission.session_id,admission.access_digest,account_id))

def revoke(db,admission,account_id,raw):
    return _result(db,'SELECT mobster_operator_account_revoke_sessions(%s,%s,%s,%s)',(admission.session_id,admission.access_digest,account_id,raw))
