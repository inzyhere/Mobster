"""Free-deployment cleanup lane; never enables a feature or invents a worker proof.

A successful authenticated request, or a dedicated operator trigger, can wake
one bounded cleanup. Durable leases coalesce processes and survive restarts.
Owner revocations and authorization expiry are independent of this best-effort
cleanup; guaranteed physical deletion still needs a verified durable worker.
"""
from __future__ import annotations
import hmac
import json
import logging
import os
import re
import threading
import time
import uuid
from .native_live_control import cleanup_ephemeral
from .ephemeral_reconciliation import reconcile

LOG=logging.getLogger(__name__)
PATH="/internal/ephemeral-cleanup"


def claim(connection):
    lease=str(uuid.uuid4())
    with connection.cursor() as c:
        c.execute("""UPDATE mobster_ephemeral_maintenance SET lease_id=%s,
            last_started_at=clock_timestamp(), next_attempt_at=clock_timestamp()+interval '10 minutes'
            WHERE singleton AND next_attempt_at<=clock_timestamp() RETURNING lease_id""",(lease,))
        return lease if c.fetchone() is not None else None


def finish(connection,lease,success):
    with connection.cursor() as c:
        c.execute("""UPDATE mobster_ephemeral_maintenance SET last_completed_at=clock_timestamp(),
            last_success=%s,next_attempt_at=clock_timestamp()+CASE WHEN %s THEN interval '5 minutes'
            ELSE interval '10 minutes' END WHERE singleton AND lease_id=%s""",(success,success,lease))


class EphemeralMaintenanceRelay:
    def __init__(self,connect,*,env=None):
        self.connect=connect
        self.env=os.environ if env is None else env
        self.lock=threading.Lock()
        self.running=False
        self.next_check=0.0

    def enabled(self):
        return (self.env.get("MOBSTER_EPHEMERAL_CLEANUP_ENABLED")=="true"
                and self.env.get("MOBSTER_EPHEMERAL_MAINTENANCE_RELAY_ENABLED")=="true")

    def token(self):
        token=self.env.get("MOBSTER_EPHEMERAL_MAINTENANCE_TOKEN_HEX","")
        return token if isinstance(token,str) and re.fullmatch(r"[0-9a-f]{64}",token) else None

    def wake(self):
        if not self.enabled():
            return False
        with self.lock:
            if self.running or time.monotonic()<self.next_check:
                return False
            self.running=True
            try:
                threading.Thread(target=self._drain,name="mobster-ephemeral-maintenance",daemon=True).start()
                return True
            except Exception:
                self.running=False
                self.next_check=time.monotonic()+60
                return False

    def _drain(self):
        lease=None
        success=False
        try:
            if not self.enabled():
                return
            # Commit before any cleanup or external I/O; another process cannot
            # race a restart into duplicate budgeted provider transactions.
            with self.connect() as con:
                lease=claim(con)
            if lease is None:
                return
            with self.connect() as con:
                con.execute("SET LOCAL statement_timeout='5s'")
                cleanup_ephemeral(con)
            with self.connect() as con:
                con.execute("SET LOCAL statement_timeout='5s'")
                success=reconcile(con,budget_factory=self.connect,batch_limit=2) is True
            # A completed pass is not proof that every provider deleted bytes.
            LOG.info("Ephemeral maintenance pass completed=%s",success)
        except Exception as error:
            LOG.warning("Ephemeral maintenance failed (%s); retry remains durable",type(error).__name__)
            success=False
        finally:
            if lease is not None:
                try:
                    with self.connect() as con:
                        finish(con,lease,success)
                except Exception:
                    LOG.warning("Ephemeral maintenance receipt unavailable; retry remains durable")
            with self.lock:
                self.running=False
                self.next_check=time.monotonic()+60

    @staticmethod
    def _reply(start,status,value,headers=()):
        body=json.dumps({"status":value},separators=(",", ":")).encode()
        start(status,[("Content-Type","application/json"),("Content-Length",str(len(body))),
                      ("Cache-Control","no-store"),*headers])
        return [body]

    def wrap(self,application):
        def handler(environ,start):
            path=environ.get("PATH_INFO","")
            auth=environ.get("HTTP_AUTHORIZATION","")
            if path==PATH:
                token=self.token()
                if not self.enabled() or token is None:
                    return self._reply(start,"404 Not Found","not_found")
                if environ.get("REQUEST_METHOD")!="POST":
                    return self._reply(start,"405 Method Not Allowed","method_not_allowed",(("Allow","POST"),))
                expected="Bearer "+token
                if not isinstance(auth,str) or len(auth)!=len(expected) or not auth.isascii() or not hmac.compare_digest(auth,expected):
                    return self._reply(start,"401 Unauthorized","unauthorized")
                if environ.get("QUERY_STRING") or environ.get("HTTP_TRANSFER_ENCODING") or environ.get("CONTENT_LENGTH","") not in ("","0"):
                    return self._reply(start,"400 Bad Request","unexpected_input")
                accepted=self.wake()
                return self._reply(start,"202 Accepted" if accepted else "429 Too Many Requests",
                                   "scheduled" if accepted else "cooldown")
            # These two endpoints guarantee a native account/session or trusted
            # edge validation in FeedHttpApi. Never use health checks or public feed.
            eligible=self.enabled() and ((path=="/v1/me/social-capabilities" and isinstance(auth,str) and auth.startswith("Bearer "))
                     or (path=="/v1/live/control/slot" and bool(environ.get("HTTP_X_MOBSTER_LIVE_EDGE_TOKEN"))))
            if not eligible:
                return application(environ,start)
            successful=False
            def tracked(status,headers,exc_info=None):
                nonlocal successful
                successful=status.startswith("2")
                return start(status,headers,exc_info)
            response=application(environ,tracked)
            def after():
                complete=False
                try:
                    yield from response
                    complete=True
                finally:
                    close=getattr(response,"close",None)
                    if callable(close):close()
                    if complete and successful:self.wake()
            return after()
        return handler
