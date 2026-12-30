"""Bounded first-party claim intake. No automatic report, takedown or rights verdict."""
import hashlib
import json
import re
import uuid
from .operator_http import _body

UUID=r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}'


def identifier(value):
    if not isinstance(value,str) or not re.fullmatch(UUID,value):raise ValueError('invalid identifier')
    return uuid.UUID(value)


def revision(value):
    if type(value) is not int or not 1<=value<2**63-1:raise ValueError('invalid revision')
    return value


def cursor(raw):
    if raw=='':return None
    match=re.fullmatch('after=('+UUID+')',raw)
    if not match:raise ValueError('invalid cursor')
    return identifier(match.group(1))


def claim_input(data):
    if not isinstance(data,dict) or set(data)!={'referenceId','candidateId','expectedReferenceRevision','statement','evidenceSha256','attested'}:
        raise ValueError('invalid claim')
    statement=data['statement']
    digest=data['evidenceSha256']
    if (not isinstance(statement,str) or not 1<=len(statement.strip())<=1000 or any(ord(c)<32 and c not in '\n\t' for c in statement)
        or not isinstance(digest,str) or not re.fullmatch(r'[0-9a-f]{64}',digest) or data['attested'] is not True):
        raise ValueError('invalid claim')
    ref,target=identifier(data['referenceId']),identifier(data['candidateId'])
    return (ref,target,revision(data['expectedReferenceRevision']),statement.strip(),bytes.fromhex(digest),True)


class ConsumerRightsClaimsHttp:
    def __init__(self,app,connect,ready=False,submit_ready=None):
        self.app=app;self.connect=connect;self.ready=ready
        self.submit_ready=ready if submit_ready is None else submit_ready

    @staticmethod
    def response(start,status,data):
        body=json.dumps(data,separators=(',',':')).encode()
        start(status,[('Content-Type','application/json'),('Cache-Control','no-store'),('Content-Length',str(len(body)))])
        return [body]

    def __call__(self,environ,start):
        path=environ.get('PATH_INFO','');method=environ.get('REQUEST_METHOD')
        if path!='/me/rights' and not path.startswith('/me/rights/'):
            return self.app(environ,start)
        candidates=re.fullmatch('/me/rights/references/('+UUID+')/candidates',path) if method=='GET' else None
        withdraw=re.fullmatch('/me/rights/claims/('+UUID+')/withdraw',path) if method=='POST' else None
        if not self.ready or not ((method=='GET' and (path in ('/me/rights/references','/me/rights/claims') or candidates))
                                  or (method=='POST' and (path=='/me/rights/claims' or withdraw))):
            return self.response(start,'404 Not Found',{'error':'not_found'})
        # A temporary operator or maintenance outage must not strand prior
        # claimants: own list/withdrawal remain readable while new intake closes.
        existing=(method=='GET' and path=='/me/rights/claims') or withdraw is not None
        if not existing and not self.submit_ready:
            return self.response(start,'404 Not Found',{'error':'not_found'})
        auth=environ.get('HTTP_AUTHORIZATION','')
        bearer=re.fullmatch(r'Bearer ([A-Za-z0-9_-]{32,2048})',auth) if isinstance(auth,str) else None
        if not bearer:return self.response(start,'401 Unauthorized',{'error':'native_session_required'})
        access=hashlib.sha256(bearer.group(1).encode('ascii')).digest()
        try:
            if method=='GET':
                _body(environ,method)
                after=cursor(environ.get('QUERY_STRING',''))
                if candidates:
                    sql='SELECT mobster_rights_claim_candidates(%s,%s,%s)'
                    args=(access,identifier(candidates.group(1)),after)
                else:
                    sql=('SELECT mobster_rights_claim_refs(%s,%s)' if path.endswith('/references')
                         else 'SELECT mobster_rights_claim_list(%s,%s)')
                    args=(access,after)
            else:
                if environ.get('QUERY_STRING'):raise ValueError('unexpected query')
                _,data=_body(environ,method)
                if withdraw:
                    if not isinstance(data,dict) or set(data)!={'expectedRevision'}:raise ValueError('invalid withdrawal')
                    sql='SELECT mobster_rights_claim_withdraw(%s,%s,%s)'
                    args=(access,identifier(withdraw.group(1)),revision(data['expectedRevision']))
                else:
                    sql='SELECT mobster_rights_claim_submit(%s,%s,%s,%s,%s,%s,%s)'
                    args=(access,*claim_input(data))
            with self.connect() as db,db.cursor() as c:
                c.execute(sql,args)
                row=c.fetchone()
            result=row[0] if row else None
            if result is None:
                # Ineligible source/target and unknown caller are intentionally
                # indistinguishable on object writes.
                return self.response(start,'401 Unauthorized' if method=='GET' and not candidates else '404 Not Found',{'error':'not_available'})
            if result.get('conflict'):return self.response(start,'409 Conflict',{'error':'claim_conflict'})
            if result.get('limited'):return self.response(start,'429 Too Many Requests',{'error':'claim_limit'})
            return self.response(start,'200 OK',result)
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
            return self.response(start,'400 Bad Request',{'error':'invalid_claim_request'})
        except Exception:
            return self.response(start,'503 Service Unavailable',{'error':'claims_unavailable'})
