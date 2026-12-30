"""Isolated, default-off native operator HTTP entry point.

Mount inside DatabaseRateLimitMiddleware, outside the consumer API. Never
interpret ordinary Bearer/Firebase credentials as operator tokens. No browser
CORS, cookie auth, open registration or generic admin/database operations.
"""
from __future__ import annotations

import base64
import json
import re
import uuid

from .operator_login import OperatorLogin
from .operator_sessions import OperatorSessions
from .factor_login import configured_factor_login,FactorUnavailable
from . import operator_dashboard,operator_cases,operator_rights,operator_appeals,operator_operations,operator_media,operator_account_security,operator_candidate_review,operator_claim_review
from .ephemeral_api import Problem

_ROUTES={
    ('POST','/admin/auth/options'):'login_options',
    ('POST','/admin/auth/verify'):'login_verify',
    ('POST','/admin/auth/challenge'):'session_challenge',
    ('POST','/admin/auth/refresh'):'refresh',
    ('POST','/admin/auth/step-up'):'step_up',
    ('GET','/admin/auth/session'):'session_read',
    ('POST','/admin/auth/logout'):'logout',
    ('GET','/admin/overview'):'overview_read',
    ('GET','/admin/health'):'health_read',
    ('GET','/admin/operations'):'operations_read',
    ('GET','/admin/cases'):'case_list',
    ('GET','/admin/references'):'reference_list',
    ('POST','/admin/references'):'reference_register',
    ('GET','/admin/appeals'):'appeal_list',
    ('GET','/admin/accounts'):'account_lookup',
    ('GET','/admin/rights-claims'):'rights_claim_list',
}
_AUDIT_READY="""
WITH target AS (
 SELECT oid,relowner FROM pg_catalog.pg_class WHERE oid=pg_catalog.to_regclass('mobster_operator_audit') AND relkind='r' AND relpersistence='p'
), roles AS (
 SELECT oid,rolsuper,rolcreaterole,rolbypassrls FROM pg_catalog.pg_roles
 WHERE rolname IN (current_user,session_user)
   OR pg_catalog.pg_has_role(current_user,oid,'MEMBER') OR pg_catalog.pg_has_role(session_user,oid,'MEMBER')
)
SELECT EXISTS(SELECT 1 FROM target WHERE pg_catalog.has_table_privilege(current_user,target.oid,'INSERT')
 AND NOT EXISTS (SELECT 1 FROM roles WHERE rolsuper OR rolcreaterole OR rolbypassrls
 OR pg_catalog.pg_has_role(roles.oid,target.relowner,'MEMBER')
 OR pg_catalog.has_table_privilege(roles.oid,target.oid,'UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
 OR pg_catalog.has_any_column_privilege(roles.oid,target.oid,'UPDATE,REFERENCES')))
"""


def configured_operator(environ, consumer_passkey):
    if environ.get('MOBSTER_OPERATOR_AUTH_READY','').strip().lower()!='true' or consumer_passkey is None:
        return None
    try:
        config=configured_factor_login({'MOBSTER_FACTOR_KEYRING_JSON':environ.get('MOBSTER_OPERATOR_FACTOR_KEYRING_JSON',''),
                                       'MOBSTER_FACTOR_ACTIVE_KEY_ID':environ.get('MOBSTER_OPERATOR_FACTOR_ACTIVE_KEY_ID','')})
        if config is None:
            return None
        consumer_factor=configured_factor_login(environ)
        if consumer_factor is not None and config.store.keyring.shares_key_material(consumer_factor.store.keyring):
            return None
        login=OperatorLogin(config.store,rp_id=environ.get('MOBSTER_OPERATOR_RP_ID',''),
            origin=environ.get('MOBSTER_OPERATOR_ANDROID_ORIGIN',''),consumer_rp_id=consumer_passkey.rp_id,
            consumer_origins=consumer_passkey.expected_origins,deployment_ready=True)
        return OperatorSessions(login)
    except (ValueError,FactorUnavailable):
        return None


def _bytes(value,maximum=128):
    if not isinstance(value,str) or len(value)>maximum*2 or not re.fullmatch(r'[A-Za-z0-9_-]+',value):
        raise ValueError('invalid proof encoding')
    decoded=base64.urlsafe_b64decode(value+'='*((-len(value))%4))
    if len(decoded)>maximum or base64.urlsafe_b64encode(decoded).rstrip(b'=').decode()!=value:
        raise ValueError('invalid proof encoding')
    return decoded


class OperatorCredentialError(ValueError):
    pass


def _token(environ):
    value=environ.get('HTTP_AUTHORIZATION','')
    if not isinstance(value,str) or not re.fullmatch(r'Operator [A-Za-z0-9_-]{43}',value):
        raise OperatorCredentialError('operator authentication required')
    return value[9:]


def _raw_target(environ,path):
    """Gunicorn supplies RAW_URI, never trust a client-provided rewrite header.

    Canonical fixed auth route paths must match the versioned raw target; an
    ASGI adapter that doesn't preserve raw targets is deliberately unsupported
    for operators until explicitly verified.
    """
    uri=environ.get('RAW_URI')
    query=environ.get('QUERY_STRING','')
    if not isinstance(uri,str) or not isinstance(query,str) or len(uri)>8192:
        raise ValueError('raw request target unavailable')
    expected='/v1'+path+('?' + query if query else '')
    query_ok=path in ('/admin/cases','/admin/references','/admin/appeals','/admin/accounts','/admin/rights-claims') or bool(re.fullmatch(r'/admin/references/[0-9a-f-]{36}/matches',path)) or bool(re.fullmatch(r'/admin/cases/[0-9a-f-]{36}/media',path))
    if uri!=expected or (query and not query_ok):
        raise ValueError('invalid auth route target')
    return uri.encode('ascii')


def _unique_object(pairs):
    result={}
    for k,v in pairs:
        if k in result:
            raise ValueError('duplicate field')
        result[k]=v
    return result


def _body(environ,method):
    if environ.get('HTTP_TRANSFER_ENCODING'):
        raise ValueError('unsupported body framing')
    raw_size=environ.get('CONTENT_LENGTH','')
    if method=='GET':
        if raw_size not in ('','0',None):
            raise ValueError('unexpected body')
        return b'',{}
    if not isinstance(raw_size,str) or not re.fullmatch(r'[0-9]{1,6}',raw_size):
        raise ValueError('invalid length')
    size=int(raw_size)
    if not 1<=size<=65536 or environ.get('CONTENT_TYPE','').split(';')[0].strip().lower()!='application/json':
        raise ValueError('invalid payload')
    raw=environ['wsgi.input'].read(size)
    if len(raw)!=size:
        raise ValueError('incomplete payload')
    obj=json.loads(raw.decode('utf-8'),object_pairs_hook=_unique_object,parse_constant=lambda _: (_ for _ in ()).throw(ValueError('invalid JSON constant')))
    if not isinstance(obj,dict):
        raise ValueError('invalid object')
    return raw,obj


def _fields(obj,*names):
    if set(obj)!=set(names):
        raise ValueError('unexpected request fields')


def _audit_ready(connection):
    with connection.cursor() as cur:
        cur.execute(_AUDIT_READY)
        return cur.fetchone()==(True,)


def _event(connection,event,result,admission=None):
    sid=None
    actor=None
    if admission is not None:
        sid,actor=admission.session_id,admission.account_id
    elif isinstance(result,dict) and isinstance(result.get('sessionId'),str):
        sid=uuid.UUID(result['sessionId'])
        # Only identifiers from trusted service output, not request JSON.
        with connection.cursor() as cur:
            cur.execute('SELECT account_id FROM mobster_operator_session WHERE session_id=%s',(sid,))
            row=cur.fetchone()
            actor=row[0] if row else None
    case_id=uuid.UUID(result['caseId']) if event in ('case_read','case_triage','case_evidence','case_decision') and result is not None else None
    reference_id=uuid.UUID(result['referenceId']) if event in ('reference_read','reference_register','reference_action','reference_matches') and result is not None else None
    appeal_id=uuid.UUID(result['appealId']) if event in ('appeal_read','appeal_evidence','appeal_decision') and result is not None else None
    with connection.cursor() as cur:
        cur.execute('INSERT INTO mobster_operator_audit(event_id,event_type,outcome,actor_id,session_id,case_id,reference_id,appeal_id) VALUES (%s,%s,%s,%s,%s,%s,%s,%s)',
                 (uuid.uuid4(),event,'success' if result is not None else 'denied',actor,sid,case_id,reference_id,appeal_id))


def _rights_claim_event(connection,event,result,admission):
    success=result is not None
    actor=admission.account_id if admission is not None else None
    sid=admission.session_id if admission is not None else None
    claim_id=uuid.UUID(result['claimId']) if success and event!='rights_claim_list' else None
    with connection.cursor() as cur:
        cur.execute("""INSERT INTO mobster_operator_audit(event_id,event_type,outcome,actor_id,session_id,rights_claim_id)
            VALUES (%s,%s,%s,%s,%s,%s)""",(uuid.uuid4(),event,'success' if success else 'denied',actor,sid,claim_id))


def _candidate_event(connection,event,result,admission):
    success=result is not None
    actor=admission.account_id if admission is not None else None
    sid=admission.session_id if admission is not None else None
    with connection.cursor() as cur:
        cur.execute("""INSERT INTO mobster_operator_audit(event_id,event_type,outcome,actor_id,session_id,reference_id,candidate_target_id)
            VALUES (%s,%s,%s,%s,%s,%s,%s)""",(uuid.uuid4(),event,'success' if success else 'denied',actor,sid,
            uuid.UUID(result['referenceId']) if success else None,uuid.UUID(result['contentId']) if success else None))


def _media_event(connection,event,admission,*,grant=None,ticket=None,success=False):
    # Only trusted service outputs or a previously committed range ticket
    # may populate identifiers. Never log provider keys, media or tokens.
    actor=admission.account_id if admission is not None else None
    sid=admission.session_id if admission is not None else None
    case_id=None;grant_id=None;range_id=None;first=None;last=None
    if grant is not None and success:
        case_id=uuid.UUID(grant['caseId']);grant_id=uuid.UUID(grant['grantId'])
        if event=='case_media_review_confirmed':range_id=uuid.UUID(grant['rangeId'])
    if ticket is not None:
        if success:case_id=ticket.case_id
        grant_id=ticket.grant_id;range_id=ticket.request_id;first=ticket.first;last=ticket.last
    with connection.cursor() as cur:
        cur.execute("""INSERT INTO mobster_operator_audit(event_id,event_type,outcome,actor_id,session_id,
            case_id,media_grant_id,media_range_id,media_first,media_last) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
            (uuid.uuid4(),event,'success' if success else 'denied',actor,sid,case_id,grant_id,range_id,first,last))


def _account_event(connection,event,result,admission):
    actor=admission.account_id if admission is not None else None
    sid=admission.session_id if admission is not None else None
    target=uuid.UUID(result['accountId']) if result is not None else None
    with connection.cursor() as cur:
        cur.execute("""INSERT INTO mobster_operator_audit(event_id,event_type,outcome,actor_id,session_id,account_target_id)
           VALUES (%s,%s,%s,%s,%s,%s)""",(uuid.uuid4(),event,'success' if result is not None else 'denied',actor,sid,target))


class _MediaRangeResponse:
    """Own the bounded response slot until WSGI consumes/closes the iterable."""
    def __init__(self,data):
        self.data=data;self.closed=False
    def __iter__(self):return self
    def __next__(self):
        if self.data is None:
            self.close()
            raise StopIteration
        data=self.data
        self.data=None
        return data
    def close(self):
        if not self.closed:
            self.closed=True
            self.data=None
            operator_media.RANGE_SLOTS.release()


class OperatorHttp:
    def __init__(self,application,connection_factory,sessions,*,media_storage=None):
        self.application=application
        self.connection_factory=connection_factory
        self.sessions=sessions
        self.media_storage=media_storage

    @staticmethod
    def _response(start_response,status,result):
        body=json.dumps(result,separators=(',',':')).encode('utf-8')
        start_response(status,[('Content-Type','application/json; charset=utf-8'),('Content-Length',str(len(body))),
              ('Cache-Control','no-store'),('Pragma','no-cache'),('X-Content-Type-Options','nosniff'),('Referrer-Policy','no-referrer')])
        return [body]

    def _media_enabled(self):
        return operator_media.configured() and operator_media.eligible_storage(self.media_storage)

    def _read_media(self,start_response,args,target,raw,case_id,media_range):
        # Audit and reserve the full bounded span in its own committed
        # database transaction. No provider I/O is permitted before commit.
        ticket=None;admission=None;slot=False;rejection=None
        try:
            with self.connection_factory() as db:
                if not _audit_ready(db):raise RuntimeError('operator audit not ready')
                admission=self.sessions.authorize_request(db,**args,method='GET',raw_target=target,body=raw)
                if admission is None:
                    rejection=('401 Unauthorized','operator_proof_required')
                elif not operator_media.RANGE_SLOTS.acquire(blocking=False):
                    rejection=('503 Service Unavailable','operator_media_busy')
                else:
                    slot=True
                    try:
                        with db.transaction():
                            ticket=operator_media.reserve(db,admission,case_id,*media_range)
                    except operator_cases.CaseUnavailable:rejection=('404 Not Found','not_found')
                    except operator_cases.CaseConflict:rejection=('409 Conflict','media_review_changed')
                    except Problem as exc:
                        if exc.status!=429:raise
                        rejection=('429 Too Many Requests','review_budget_exhausted')
                _media_event(db,'case_media_range_reserved',admission,ticket=ticket,success=ticket is not None)
            # Exit the connection context before returning a response or
            # invoking storage. A failed commit skips the provider entirely.
            if rejection is not None:
                return self._response(start_response,rejection[0],{'error':rejection[1]})
            if ticket is None or admission is None:
                raise RuntimeError('review reservation missing')
            data=None
            try:
                data=operator_media.fetch_chunk(self.media_storage,ticket)
                if not isinstance(data,bytes) or len(data)!=ticket.length:
                    data=None
            except Exception:
                # Reservation remains spent. No upstream error, URL or key
                # reaches logs, clients or the append-only audit.
                data=None
            verified=False
            with self.connection_factory() as db:
                if not _audit_ready(db):raise RuntimeError('operator audit not ready')
                if data is not None:
                    try:
                        with db.transaction():
                            verified=operator_media.revalidate(db,self.sessions,admission,ticket)
                            if verified:operator_media.mark_ready(db,admission,ticket)
                    except Exception:
                        verified=False
                _media_event(db,'case_media_range_ready',admission,ticket=ticket,success=verified)
            if not verified:
                return self._response(start_response,'503 Service Unavailable',{'error':'operator_media_unavailable'})
            # This is a response prepared after revalidation, not proof of
            # receipt, playback or a human evidence review.
            start_response('206 Partial Content',[
                ('Content-Type',ticket.snapshot.mime_type),('Content-Length',str(ticket.length)),
                ('Content-Range',f'bytes {ticket.first}-{ticket.last}/{ticket.snapshot.size}'),
                ('X-Mobster-Review-Range-Id',str(ticket.request_id)),
                ('Cache-Control','private, no-store, max-age=0'),('Vary','Authorization'),
                ('Pragma','no-cache'),('X-Content-Type-Options','nosniff'),('Referrer-Policy','no-referrer')])
            response=_MediaRangeResponse(data)
            slot=False
            return response
        except Exception:
            return self._response(start_response,'503 Service Unavailable',{'error':'operator_media_unavailable'})
        finally:
            if slot:operator_media.RANGE_SLOTS.release()

    def __call__(self,environ,start_response):
        path=environ.get('PATH_INFO','')
        if path!='/admin' and not path.startswith('/admin/'):
            return self.application(environ,start_response)
        method=environ.get('REQUEST_METHOD','')
        operation=_ROUTES.get((method,path))
        case_match=re.fullmatch(r'/admin/cases/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})',path)
        if method=='GET' and case_match:
            operation='case_read'
        action_match=re.fullmatch(r'/admin/cases/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})/(triage|evidence|decisions)',path)
        if method=='POST' and action_match:
            operation={'triage':'case_triage','evidence':'case_evidence','decisions':'case_decision'}[action_match.group(2)]
        media_match=re.fullmatch(r'/admin/cases/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})/(media-grant|media-confirm|media)',path)
        if media_match:
            if method=='POST' and media_match.group(2)=='media-grant':operation='case_media_grant'
            elif method=='POST' and media_match.group(2)=='media-confirm':operation='case_media_review_confirmed'
            elif method=='GET' and media_match.group(2)=='media':operation='case_media_range_reserved'
        reference_match=re.fullmatch(r'/admin/references/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})(?:/(matches|actions))?',path)
        if reference_match:
            suffix=reference_match.group(2)
            if method=='GET' and suffix is None:operation='reference_read'
            elif method=='GET' and suffix=='matches':operation='reference_matches'
            elif method=='POST' and suffix=='actions':operation='reference_action'
        candidate_match=re.fullmatch(r'/admin/references/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})/matches/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})(/review)?',path)
        if candidate_match:
            if method=='GET' and candidate_match.group(3) is None:operation='reference_candidate_read'
            elif method=='POST' and candidate_match.group(3):operation='reference_candidate_review'
        appeal_match=re.fullmatch(r'/admin/appeals/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})(?:/(evidence|decisions))?',path)
        if appeal_match:
            suffix=appeal_match.group(2)
            if method=='GET' and suffix is None:operation='appeal_read'
            elif method=='POST' and suffix=='evidence':operation='appeal_evidence'
            elif method=='POST' and suffix=='decisions':operation='appeal_decision'
        rights_claim_match=re.fullmatch(r'/admin/rights-claims/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})(?:/(evidence|actions))?',path)
        if rights_claim_match:
            suffix=rights_claim_match.group(2)
            if method=='GET' and suffix is None:operation='rights_claim_read'
            elif method=='POST' and suffix=='evidence':operation='rights_claim_evidence'
            elif method=='POST' and suffix=='actions':operation='rights_claim_decision'
        account_match=re.fullmatch(r'/admin/accounts/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})(/session-revocation)?',path)
        if account_match:
            if method=='GET' and account_match.group(2) is None:operation='account_read'
            elif method=='POST' and account_match.group(2):operation='account_sessions_revoke'
        if operation is None or self.sessions is None or (operation in ('case_media_grant','case_media_range_reserved','case_media_review_confirmed') and not self._media_enabled()) or (operation in ('account_lookup','account_read','account_sessions_revoke') and not operator_account_security.configured()) or (operation in ('reference_candidate_read','reference_candidate_review') and not operator_candidate_review.configured()) or (operation.startswith('rights_claim_') and not operator_claim_review.configured()):
            return self._response(start_response,'404 Not Found',{'error':'not_found'})
        try:
            target=_raw_target(environ,path)
            raw,data=_body(environ,method)
            if operation=='case_media_range_reserved':
                if any(environ.get(header) for header in ('HTTP_RANGE','HTTP_IF_RANGE','HTTP_IF_MATCH','HTTP_IF_NONE_MATCH')):
                    raise ValueError('range is signed in canonical query')
                media_range=operator_media.range_input(environ.get('QUERY_STRING',''))
            username=operator_account_security.query_input(environ.get('QUERY_STRING','')) if operation=='account_lookup' else None
            claim_after=operator_claim_review.query(environ.get('QUERY_STRING','')) if operation=='rights_claim_list' else None
            case_filter=operator_dashboard.case_query(environ.get('QUERY_STRING','')) if operation=='case_list' else None
            appeal_filter=operator_appeals.query_input(environ.get('QUERY_STRING','')) if operation=='appeal_list' else None
            reference_filter=operator_rights.query_input(environ.get('QUERY_STRING',''),matches=operation=='reference_matches') if operation in ('reference_list','reference_matches') else None
            if operation=='login_options':
                _fields(data,'deviceId')
                args={'device_id':uuid.UUID(data['deviceId'])}
            elif operation=='login_verify':
                _fields(data,'challenge','credential','signature','code')
                args={'challenge':data['challenge'],'credential':data['credential'],'signature_der':_bytes(data['signature'],72),'code':data['code']}
            elif operation=='session_challenge':
                _fields(data,'kind','contextSha256')
                args={'token':_token(environ),'kind':data['kind'],
                      'context_sha256':None if data['contextSha256'] is None else _bytes(data['contextSha256'],32)}
            else:
                args={'token':_token(environ),'challenge':environ.get('HTTP_X_MOBSTER_OPERATOR_CHALLENGE'),
                      'signature_der':_bytes(environ.get('HTTP_X_MOBSTER_OPERATOR_SIGNATURE'),72)}
                if operation=='step_up':
                    _fields(data,'actionSha256','credential','code')
                    args.update(action_sha256=_bytes(data['actionSha256'],32),credential=data['credential'],code=data['code'])
                elif operation=='account_sessions_revoke':
                    operator_account_security.action_input(data)
                    receipt=environ.get('HTTP_X_MOBSTER_OPERATOR_STEP_UP')
                    if not isinstance(receipt,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',receipt):
                        raise OperatorCredentialError('step-up required')
                elif operation in ('case_media_grant','case_media_review_confirmed'):
                    if operation=='case_media_grant':media_revision=operator_media.issue_input(data)
                    else:media_confirmation=operator_media.confirm_input(data)
                    receipt=environ.get('HTTP_X_MOBSTER_OPERATOR_STEP_UP')
                    if not isinstance(receipt,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',receipt):
                        raise OperatorCredentialError('step-up required')
                elif operation in ('appeal_evidence','appeal_decision'):
                    (operator_appeals.evidence_input if operation=='appeal_evidence' else operator_appeals.decision_input)(data)
                    receipt=environ.get('HTTP_X_MOBSTER_OPERATOR_STEP_UP')
                    if not isinstance(receipt,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',receipt):
                        raise OperatorCredentialError('step-up required')
                elif operation in ('rights_claim_evidence','rights_claim_decision'):
                    operator_claim_review.action_input(data,operation)
                    receipt=environ.get('HTTP_X_MOBSTER_OPERATOR_STEP_UP')
                    if not isinstance(receipt,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',receipt):
                        raise OperatorCredentialError('step-up required')
                elif operation=='reference_candidate_review':
                    operator_candidate_review.action_input(data)
                    receipt=environ.get('HTTP_X_MOBSTER_OPERATOR_STEP_UP')
                    if not isinstance(receipt,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',receipt):
                        raise OperatorCredentialError('step-up required')
                elif operation in ('reference_register','reference_action'):
                    reference_args=(operator_rights.register_input if operation=='reference_register' else operator_rights.action_input)(data)
                    receipt=environ.get('HTTP_X_MOBSTER_OPERATOR_STEP_UP')
                    if not isinstance(receipt,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',receipt):
                        raise OperatorCredentialError('step-up required')
                elif operation in ('case_triage','case_evidence','case_decision'):
                    parser={'case_triage':operator_cases.triage_input,'case_evidence':operator_cases.evidence_input,
                            'case_decision':operator_cases.decision_input}[operation]
                    case_args=parser(data)
                    if operation!='case_triage':
                        receipt=environ.get('HTTP_X_MOBSTER_OPERATOR_STEP_UP')
                        if not isinstance(receipt,str) or not re.fullmatch(r'[A-Za-z0-9_-]{43}',receipt):
                            raise OperatorCredentialError('step-up required')
                else:
                    _fields(data)
            if operation in ('login_verify','step_up') and (not isinstance(args['code'],str) or not re.fullmatch(r'[0-9]{6}',args['code'])):
                raise ValueError('invalid code')
        except OperatorCredentialError:
            return self._response(start_response,'401 Unauthorized',{'error':'operator_proof_required'})
        except (ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError):
            return self._response(start_response,'400 Bad Request',{'error':'invalid_operator_request'})
        if operation=='case_media_range_reserved':
            return self._read_media(start_response,args,target,raw,uuid.UUID(media_match.group(1)),media_range)
        try:
            with self.connection_factory() as db:
                if not _audit_ready(db):
                    raise RuntimeError('operator audit not ready')
                admission=None
                case_error=None
                if operation=='login_options': result=self.sessions.login.begin(db,**args)
                elif operation=='login_verify': result=self.sessions.login.complete(db,**args)
                elif operation=='session_challenge': result=self.sessions.begin(db,**args)
                elif operation=='refresh': result=self.sessions.rotate(db,**args)
                elif operation=='step_up': result=self.sessions.step_up(db,**args)
                else:
                    admission=self.sessions.authorize_request(db,**args,method=method,raw_target=target,body=raw)
                    result=None
                    if admission is not None:
                        if operation=='session_read':
                            result={'audience':'mobster-operator','sessionId':str(admission.session_id)}
                        elif operation=='overview_read': result=operator_dashboard.overview(db)
                        elif operation=='health_read': result=operator_dashboard.health(db)
                        elif operation=='operations_read': result=operator_operations.snapshot(db)
                        elif operation=='case_list': result=operator_dashboard.list_cases(db,admission,**case_filter)
                        elif operation=='case_read': result=operator_dashboard.case_detail(db,admission,uuid.UUID(case_match.group(1)))
                        elif operation in ('case_media_grant','case_media_review_confirmed'):
                            if self.sessions.consume_step_up(db,admission,receipt):
                                try:
                                    with db.transaction():
                                        if operation=='case_media_grant':result=operator_media.issue(db,admission,uuid.UUID(media_match.group(1)),media_revision)
                                        else:result=operator_media.confirm(db,admission,uuid.UUID(media_match.group(1)),*media_confirmation)
                                except operator_cases.CaseUnavailable:case_error='not_found'
                                except operator_cases.CaseConflict as exc:case_error=str(exc)
                        elif operation in ('account_lookup','account_read','account_sessions_revoke'):
                            if operation!='account_sessions_revoke' or self.sessions.consume_step_up(db,admission,receipt):
                                try:
                                    with db.transaction():
                                        if operation=='account_lookup':result=operator_account_security.lookup(db,admission,username)
                                        elif operation=='account_read':result=operator_account_security.detail(db,admission,uuid.UUID(account_match.group(1)))
                                        else:result=operator_account_security.revoke(db,admission,uuid.UUID(account_match.group(1)),raw)
                                except operator_cases.CaseUnavailable:case_error='not_found'
                                except operator_cases.CaseConflict as exc:case_error=str(exc)
                        elif operation=='appeal_list': result=operator_appeals.list_appeals(db,admission,**appeal_filter)
                        elif operation=='appeal_read': result=operator_appeals.detail(db,admission,uuid.UUID(appeal_match.group(1)))
                        elif operation in ('appeal_evidence','appeal_decision'):
                            if self.sessions.consume_step_up(db,admission,receipt):
                                try:
                                    with db.transaction():
                                        if operation=='appeal_evidence': result=operator_appeals.evidence(db,admission,uuid.UUID(appeal_match.group(1)),raw)
                                        else: result=operator_appeals.decide(db,admission,uuid.UUID(appeal_match.group(1)),raw,data)
                                except operator_cases.CaseUnavailable:case_error='not_found'
                                except operator_cases.CaseConflict as exc:case_error=str(exc)
                        elif operation.startswith('rights_claim_'):
                            if operation in ('rights_claim_list','rights_claim_read') or self.sessions.consume_step_up(db,admission,receipt):
                                try:
                                    with db.transaction():
                                        if operation=='rights_claim_list':result=operator_claim_review.page(db,admission,claim_after)
                                        else:
                                            cid=uuid.UUID(rights_claim_match.group(1))
                                            if operation=='rights_claim_read':result=operator_claim_review.detail(db,admission,cid)
                                            elif operation=='rights_claim_evidence':result=operator_claim_review.evidence(db,admission,cid,raw)
                                            else:result=operator_claim_review.decide(db,admission,cid,raw)
                                except operator_cases.CaseUnavailable:case_error='not_found'
                                except operator_cases.CaseConflict as exc:case_error=str(exc)
                        elif operation in ('reference_candidate_read','reference_candidate_review'):
                            if operation=='reference_candidate_read' or self.sessions.consume_step_up(db,admission,receipt):
                                try:
                                    with db.transaction():
                                        ids=(uuid.UUID(candidate_match.group(1)),uuid.UUID(candidate_match.group(2)))
                                        if operation=='reference_candidate_read':result=operator_candidate_review.detail(db,admission,*ids)
                                        else:result=operator_candidate_review.review(db,admission,*ids,raw)
                                except operator_cases.CaseUnavailable:case_error='not_found'
                                except operator_cases.CaseConflict as exc:case_error=str(exc)
                        elif operation=='reference_list': result=operator_rights.list_references(db,**reference_filter)
                        elif operation=='reference_read': result=operator_rights.detail(db,uuid.UUID(reference_match.group(1)))
                        elif operation in ('reference_matches','reference_register','reference_action'):
                            if operation=='reference_matches' or self.sessions.consume_step_up(db,admission,receipt):
                                try:
                                    with db.transaction():
                                        if operation=='reference_matches': result=operator_rights.matches(db,admission,uuid.UUID(reference_match.group(1)),**reference_filter)
                                        elif operation=='reference_register': result=operator_rights.register(db,admission,**reference_args)
                                        else: result=operator_rights.change(db,admission,uuid.UUID(reference_match.group(1)),**reference_args)
                                except operator_cases.CaseUnavailable:
                                    case_error='not_found'
                                except operator_cases.CaseConflict as exc:
                                    case_error=str(exc)
                        elif operation in ('case_triage','case_evidence','case_decision'):
                            if operation=='case_triage' or self.sessions.consume_step_up(db,admission,receipt):
                                try:
                                    with db.transaction():
                                        handler={'case_triage':operator_cases.triage,'case_evidence':operator_cases.evidence,
                                                 'case_decision':operator_cases.decide}[operation]
                                        result=handler(db,admission,uuid.UUID(action_match.group(1)),**case_args)
                                except operator_cases.CaseUnavailable:
                                    case_error='not_found'
                                except operator_cases.CaseConflict as exc:
                                    case_error=str(exc)
                        elif operation=='logout' and self.sessions.logout(db,admission):
                            result={'loggedOut':True}
                # Record outcome before committing credentials/nonces or actions.
                if operation in ('case_media_grant','case_media_review_confirmed'):
                    _media_event(db,operation,admission,grant=result,success=result is not None)
                elif operation in ('account_lookup','account_read','account_sessions_revoke'):
                    _account_event(db,operation,result,admission)
                elif operation in ('reference_candidate_read','reference_candidate_review'):
                    _candidate_event(db,operation,result,admission)
                elif operation.startswith('rights_claim_'):
                    _rights_claim_event(db,operation,result,admission)
                else:_event(db,operation,result,admission)
            if case_error is not None:
                if case_error=='not_found': return self._response(start_response,'404 Not Found',{'error':'not_found'})
                return self._response(start_response,'409 Conflict',{'error':'rights_claim_conflict' if operation.startswith('rights_claim_') else 'appeal_conflict' if operation.startswith('appeal_') else ('reference_conflict' if operation.startswith('reference_') else ('account_conflict' if operation.startswith('account_') else 'case_conflict')),'detail':case_error})
            if result is None and operation in ('case_read','reference_read','appeal_read') and admission is not None:
                return self._response(start_response,'404 Not Found',{'error':'not_found'})
            if result is None:
                return self._response(start_response,'401 Unauthorized',{'error':'operator_proof_required'})
            return self._response(start_response,'200 OK',result)
        except Exception:
            # Never dump privileged request bodies, SQL errors or raw keys.
            return self._response(start_response,'503 Service Unavailable',{'error':'operator_unavailable'})
