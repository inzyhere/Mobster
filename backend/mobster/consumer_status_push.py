"""Exact current recipient/binding resolver for opaque status hints."""
import hashlib,json,re,uuid

UUID=r'[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}'

class ConsumerStatusPushHttp:
    def __init__(self,app,connect,ready=False):
        self.app=app;self.connect=connect;self.ready=ready
    @staticmethod
    def response(start,status,data):
        body=json.dumps(data,separators=(',',':')).encode()
        start(status,[('Content-Type','application/json'),('Cache-Control','no-store'),('Content-Length',str(len(body)))])
        return [body]
    def __call__(self,environ,start):
        path=environ.get('PATH_INFO','')
        if not path.startswith('/me/status-updates/'):return self.app(environ,start)
        match=re.fullmatch('/me/status-updates/('+UUID+')/push',path)
        if not self.ready or environ.get('REQUEST_METHOD')!='GET' or not match:
            return self.response(start,'404 Not Found',{'error':'not_found'})
        header=environ.get('HTTP_AUTHORIZATION','')
        auth=re.fullmatch(r'Bearer ([A-Za-z0-9_-]{32,2048})',header) if isinstance(header,str) else None
        if not auth:return self.response(start,'401 Unauthorized',{'error':'native_session_required'})
        binding=re.fullmatch('bindingId=('+UUID+')',environ.get('QUERY_STRING',''))
        if not binding or environ.get('CONTENT_LENGTH','') not in ('','0',None) or environ.get('HTTP_TRANSFER_ENCODING'):
            return self.response(start,'400 Bad Request',{'error':'invalid_status_request'})
        try:
            with self.connect() as db,db.cursor() as c:
                c.execute('SELECT mobster_status_push_destination(%s,%s,%s)',(hashlib.sha256(auth.group(1).encode('ascii')).digest(),
                    uuid.UUID(match.group(1)),uuid.UUID(binding.group(1))))
                row=c.fetchone()
            result=row[0] if row else None
            return self.response(start,'200 OK',result) if result else self.response(start,'404 Not Found',{'error':'not_available'})
        except Exception:
            return self.response(start,'503 Service Unavailable',{'error':'status_unavailable'})
