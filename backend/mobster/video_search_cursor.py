"""Compact signed continuation with independent retrieval-lane offsets.

A failed source does not advance. Public search cursors contain no raw query,
user identity, history or URLs. V2 carries a bounded, scoped fingerprint
window; clients still deduplicate the entire chain by video_id.
"""
import base64
import hashlib
import hmac
import json
import re
import time

MAX_CURSOR=2048
MAX_PAGE=100
MAX_FAILURES=3
MAX_SEEN=48
_DOMAIN=b"mobster-video-search-v1\0"


class InvalidVideoCursor(ValueError):
    pass


class VideoSearchCursor:
    def __init__(self,secret,clock=time.time):
        if not isinstance(secret,bytes) or len(secret)<32:
            raise ValueError("video cursor secret requires 32 bytes")
        self.secret,self.clock=secret,clock

    def scope(self,query,limit,names,owner=None):
        raw=json.dumps([query,limit,list(names)],separators=(",",":"),
            ensure_ascii=False).encode()
        if owner is None:
            return hashlib.sha256(raw).hexdigest()
        return hmac.new(self.secret,b"mobster-search-owner-v1\0"+owner.encode()+b"\0"+raw,hashlib.sha256).hexdigest()

    def _mac(self,raw):
        return hmac.new(self.secret,_DOMAIN+raw,hashlib.sha256).digest()

    @staticmethod
    def initial(names,page=0):
        return {name:[page,0,False] for name in names}

    @staticmethod
    def advance(state,completed):
        output={}
        for name,(position,failures,done) in state.items():
            if done:
                output[name]=[position,failures,True]
            elif name in completed:
                _,more=completed[name]
                output[name]=[min(position+1,MAX_PAGE),0,not more or position>=MAX_PAGE]
            else:
                failures=min(failures+1,MAX_FAILURES)
                output[name]=[position,failures,failures>=MAX_FAILURES]
        return output

    def fingerprint(self,scope,video_id):
        digest=hmac.new(self.secret,b"mobster-video-seen-v2\0"+scope.encode()+b"\0"+video_id.encode(),hashlib.sha256).digest()[:12]
        return base64.urlsafe_b64encode(digest).decode()

    def issue(self,scope,page,state,*,seen=()):
        if not 1<=page<=MAX_PAGE:
            raise InvalidVideoCursor("invalid video cursor page")
        recent=list(dict.fromkeys(seen))[-MAX_SEEN:]
        if any(not isinstance(tag,str) or not re.fullmatch(r"[A-Za-z0-9_-]{16}",tag) for tag in recent):
            raise InvalidVideoCursor("invalid seen fingerprints")
        raw=json.dumps([2,int(self.clock())+1800,scope,page,state,recent],
            separators=(",",":"),sort_keys=True).encode()
        token=base64.urlsafe_b64encode(raw+self._mac(raw)).decode().rstrip("=")
        if len(token)>MAX_CURSOR:
            raise InvalidVideoCursor("video cursor too large")
        return token

    def resolve(self,token,scope,page,names):
        state,_=self.resolve_with_seen(token,scope,page,names)
        return state

    def resolve_with_seen(self,token,scope,page,names):
        try:
            if not isinstance(token,str) or not 1<=len(token)<=MAX_CURSOR or not re.fullmatch(r"[A-Za-z0-9_-]+",token):
                raise ValueError()
            decoded=base64.b64decode(token+"="*(-len(token)%4),altchars=b"-_",validate=True)
            if base64.urlsafe_b64encode(decoded).decode().rstrip("=")!=token:
                raise ValueError()
            raw,sig=decoded[:-32],decoded[-32:]
            if not hmac.compare_digest(sig,self._mac(raw)):
                raise ValueError()
            payload=json.loads(raw)
            if not isinstance(payload,list) or len(payload) not in (5,6):
                raise ValueError()
            version,expiry,actual_scope,actual_page,state=payload[:5]
            if (type(version) is not int or (version,len(payload)) not in {(1,5),(2,6)} or type(expiry) is not int or not int(self.clock())<expiry<=int(self.clock())+1800
                    or actual_scope!=scope or type(actual_page) is not int or actual_page!=page
                    or not 1<=page<=MAX_PAGE or not isinstance(state,dict) or set(state)!=set(names)):
                raise ValueError()
            for position,failures,done in state.values():
                if (type(position) is not int or not 0<=position<=MAX_PAGE
                        or type(failures) is not int or not 0<=failures<=MAX_FAILURES
                        or type(done) is not bool or (failures==MAX_FAILURES and not done)):
                    raise ValueError()
            seen=payload[5] if version==2 else []
            if (not isinstance(seen,list) or len(seen)>MAX_SEEN or
                    any(not isinstance(tag,str) or not re.fullmatch(r"[A-Za-z0-9_-]{16}",tag) for tag in seen) or
                    len(set(seen))!=len(seen)):
                raise ValueError()
            return state,seen
        except (ValueError,TypeError,UnicodeError,KeyError):
            raise InvalidVideoCursor("invalid or expired video cursor") from None
