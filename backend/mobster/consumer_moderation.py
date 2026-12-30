"""Authenticated recipient notice/appeal intake; never self-restore content."""
import hashlib
import json
import re
import uuid
from .auth_service import PasswordAuthService
from .operator_dashboard import _cursor,_parse_cursor
from .operator_http import _body


def query(raw):
    if not isinstance(raw,str) or len(raw)>220:raise ValueError('invalid notice query')
    args={}
    if raw:
        for field in raw.split('&'):
            if not re.fullmatch(r'(limit|cursor)=[A-Za-z0-9_-]+',field):raise ValueError('invalid notice query')
            k,v=field.split('=',1)
            if k in args:raise ValueError('duplicate filter')
            args[k]=v
    limit=args.get('limit','25')
    if not re.fullmatch(r'[1-9][0-9]?',limit) or not 1<=int(limit)<=50:raise ValueError('invalid limit')
    return int(limit),_parse_cursor(args.get('cursor'))


def list_notices(db,owner,limit,cursor):
    sql="""SELECT n.notice_id,n.subject_kind,n.subject_id,n.action,n.policy_code,n.effect,n.created_at,n.read_at,
      a.appeal_id,a.state,a.revision,z.action,z.reason_code,z.effect,
      (a.appeal_id IS NULL AND n.action='hold' AND n.effect='held' AND n.created_at>clock_timestamp()-interval '30 days') FROM mobster_moderation_notice n LEFT JOIN mobster_moderation_appeal a
      ON a.notice_id=n.notice_id AND a.recipient_id=n.recipient_id LEFT JOIN mobster_moderation_appeal_resolution z ON z.appeal_id=a.appeal_id AND z.recipient_id=n.recipient_id WHERE n.recipient_id=%s"""
    args=[owner]
    if cursor is not None:sql+=" AND (n.created_at,n.notice_id)<(%s,%s)";args.extend(cursor)
    args.append(limit+1)
    with db.cursor() as c:
        c.execute(sql+" ORDER BY n.created_at DESC,n.notice_id DESC LIMIT %s",tuple(args));rows=c.fetchall()
    return {'items':[{'noticeId':str(r[0]),'subjectKind':r[1],'subjectId':str(r[2]),'action':r[3],
      'policyCode':r[4],'effect':r[5],'createdAt':r[6].isoformat(),'read':r[7] is not None,'appealEligible':r[14],
      'appeal':{'appealId':str(r[8]),'state':r[9],'revision':r[10],'resolution':{'action':r[11],'reasonCode':r[12],'effect':r[13]} if r[11] else None} if r[8] else None} for r in rows[:limit]],
      'nextCursor':_cursor(rows[limit-1][6],rows[limit-1][0]) if len(rows)>limit else None}


def submit_appeal(db,owner,notice,data):
    if set(data)!={'reason','statement'} or data['reason'] not in ('mistake','context','rights','other'):
        raise ValueError('invalid appeal')
    statement=data['statement']
    if not isinstance(statement,str) or not 1<=len(statement.strip())<=1000:raise ValueError('invalid statement')
    with db.cursor() as c:
        c.execute("""SELECT 1 FROM mobster_moderation_notice WHERE notice_id=%s AND recipient_id=%s
          AND action='hold' AND effect='held' AND created_at>clock_timestamp()-interval '30 days' FOR UPDATE""",(notice,owner))
        if c.fetchone() is None:return None
        c.execute("""INSERT INTO mobster_moderation_appeal(appeal_id,notice_id,recipient_id,reason,statement)
              VALUES (%s,%s,%s,%s,%s) ON CONFLICT(notice_id) DO NOTHING RETURNING appeal_id,state,revision""",
            (uuid.uuid4(),notice,owner,data['reason'],statement.strip()))
        row=c.fetchone()
        if not row:
            c.execute("SELECT appeal_id,state,revision FROM mobster_moderation_appeal WHERE notice_id=%s AND recipient_id=%s",(notice,owner));row=c.fetchone()
        return {'appealId':str(row[0]),'state':row[1],'revision':row[2]} if row else None


def withdraw(db,owner,notice,data):
    if set(data)!={'expectedRevision'} or type(data['expectedRevision']) is not int or not 1<=data['expectedRevision']<2**63-1:raise ValueError('invalid revision')
    with db.cursor() as c:
        c.execute("""UPDATE mobster_moderation_appeal SET state='withdrawn',revision=revision+1,updated_at=clock_timestamp()
           WHERE notice_id=%s AND recipient_id=%s AND state IN ('submitted','under_review') AND revision=%s
           RETURNING appeal_id,state,revision""",(notice,owner,data['expectedRevision']))
        row=c.fetchone()
    return {'appealId':str(row[0]),'state':row[1],'revision':row[2]} if row else None


class ConsumerModerationHttp:
    def __init__(self,application,connection_factory,ready=False):
        self.application=application;self.connection_factory=connection_factory;self.ready=ready
    @staticmethod
    def reply(start,status,data):
        body=json.dumps(data,separators=(',',':')).encode()
        start(status,[('Content-Type','application/json'),('Cache-Control','no-store'),('Content-Length',str(len(body)))])
        return [body]
    def _push_status(self,db,owner,bearer,notice,raw_query):
        binding=re.fullmatch(r'bindingId=([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})',raw_query)
        if not binding:raise ValueError('exact binding required')
        with db.cursor() as c:
            c.execute("""SELECT 1 FROM mobster_moderation_notice n
              JOIN fluxhub_auth_session s ON s.account_id=n.recipient_id
              JOIN mobster_push_device d ON d.session_id=s.session_id
              JOIN fluxhub_account a ON a.account_id=s.account_id AND a.account_status='active'
              WHERE n.notice_id=%s AND n.recipient_id=%s AND n.read_at IS NULL
              AND n.created_at>clock_timestamp()-interval '20 minutes'
              AND d.binding_id=%s AND s.access_token_sha256=%s AND s.revoked_at IS NULL
              AND s.access_expires_at>now() AND mobster_consumer_session_assured(s.account_id,s.consumer_factor_id)""",
              (notice,owner,uuid.UUID(binding.group(1)),hashlib.sha256(bearer.encode('ascii')).digest()))
            return {'unread':True} if c.fetchone() else None

    def __call__(self,environ,start):
        path=environ.get('PATH_INFO','')
        if not (path=='/me/moderation/notices' or path.startswith('/me/moderation/notices/')):
            return self.application(environ,start)
        method=environ.get('REQUEST_METHOD')
        match=re.fullmatch(r'/me/moderation/notices/([0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12})/(read|appeal|withdraw|push)',path)
        if not self.ready or not ((path=='/me/moderation/notices' and method=='GET') or (match and ((match.group(2)=='push' and method=='GET') or (match.group(2)!='push' and method=='POST')))):
            return self.reply(start,'404 Not Found',{'error':'not_found'})
        header=environ.get('HTTP_AUTHORIZATION','')
        token=re.fullmatch(r'Bearer ([A-Za-z0-9_-]{32,2048})',header) if isinstance(header,str) else None
        if not token:return self.reply(start,'401 Unauthorized',{'error':'native_session_required'})
        try:
            with self.connection_factory() as db:
                owner=PasswordAuthService.authenticate_access_token(db,token.group(1))
                if not owner:
                    result=None;status='401 Unauthorized'
                else:
                    # Only a verified native session may set the local RLS viewer.
                    with db.cursor() as c:c.execute("SELECT set_config('mobster.viewer',%s,true)",(owner,))
                    if match and match.group(2)=='push':
                        result=self._push_status(db,owner,token.group(1),uuid.UUID(match.group(1)),environ.get('QUERY_STRING',''))
                    elif method=='GET':
                        limit,cursor=query(environ.get('QUERY_STRING',''));result=list_notices(db,owner,limit,cursor)
                    else:
                        if environ.get('QUERY_STRING'):raise ValueError('unexpected query')
                        _,data=_body(environ,method);notice=uuid.UUID(match.group(1))
                        if match.group(2)=='appeal':result=submit_appeal(db,owner,notice,data)
                        elif match.group(2)=='withdraw':result=withdraw(db,owner,notice,data)
                        else:
                            if data:raise ValueError('unexpected fields')
                            with db.cursor() as c:
                                c.execute("""UPDATE mobster_moderation_notice SET read_at=COALESCE(read_at,clock_timestamp())
                                 WHERE notice_id=%s AND recipient_id=%s RETURNING notice_id""",(notice,owner))
                                result={'read':True} if c.fetchone() else None
                    status='200 OK' if result is not None else '404 Not Found'
            return self.reply(start,status,result if result is not None else {'error':'not_available'})
        except (ValueError,TypeError,KeyError,AttributeError,RecursionError):
            return self.reply(start,'400 Bad Request',{'error':'invalid_notice_request'})
        except Exception:
            return self.reply(start,'503 Service Unavailable',{'error':'notices_unavailable'})
