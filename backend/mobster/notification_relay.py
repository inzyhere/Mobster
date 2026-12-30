"""Bounded demand-driven notification relay for the existing WSGI service.

No extra paid service and no external keep-alive. Durable queues survive an
instance sleep/restart. The dedicated dispatcher remains available for an
always-on deployment; delivery is explicitly gated until credentials exist.
"""
import logging
import os
import threading
import time

from .publication_notifications import drain_publication_notices
from .live_notifications import drain_live_notices
from .push_outbox import process_one

LOG = logging.getLogger(__name__)


class NotificationRelay:
    def __init__(self, connect, *, env=None):
        self.connect = connect
        self.env = os.environ if env is None else env
        self._lock = threading.Lock()
        self._running = False
        self._next = 0.0
        self._transport = None
        self._transport_retry = 0.0
        self._claim_cleanup_next = 0.0
        self._status_cleanup_next = 0.0

    def wake(self):
        # Health checks must not keep the free database awake. Called only
        # after a real API request is completed, never from a write transaction.
        with self._lock:
            now = time.monotonic()
            if self._running or now < self._next:
                return
            self._running = True
            try:
                threading.Thread(target=self._drain, name="mobster-notification-relay", daemon=True).start()
            except Exception:
                self._running = False
                self._next = now + 10

    def _push(self):
        if self.env.get("MOBSTER_NATIVE_PUSH_DELIVERY_ENABLED", "false").lower() != "true":
            return
        if self._transport is None:
            if time.monotonic() < self._transport_retry:
                return
            try:
                from .push_transport import FcmTransport
                self._transport = FcmTransport.from_adc(self.env["MOBSTER_FCM_PROJECT_ID"])
            except Exception:
                self._transport_retry = time.monotonic() + 300
                LOG.warning("Native push credentials unavailable")
                return
        if self.env.get("MOBSTER_STATUS_PUSH_READY","false").lower()=="true":
            from . import moderation_push
            try:
                for _ in range(4):
                    result=moderation_push.process_one(self.connect,self._transport,status_lane=True)
                    if result in {"idle","retry","configuration_error"}:break
                if result=="configuration_error":
                    self._transport=None;self._transport_retry=time.monotonic()+300
                    return
            except Exception:
                LOG.warning("Status push relay unavailable")
        # Newer Android releases recognize the separate moderation envelope.
        # Both gates must be deliberately activated after backend + client verification.
        if self.env.get("MOBSTER_MODERATION_PUSH_READY","false").lower()=="true" and self.env.get("MOBSTER_MODERATION_NOTICE_READY","false").lower()=="true":
            from . import moderation_push
            try:
                for _ in range(4):
                    moderation_status=moderation_push.process_one(self.connect,self._transport)
                    if moderation_status in {"idle","retry","configuration_error"}:
                        break
                with self.connect() as db:
                    moderation_push.reconcile(db)
                if moderation_status=="configuration_error":
                    self._transport=None
                    self._transport_retry=time.monotonic()+300
                    return
            except Exception:
                LOG.warning("Moderation push relay unavailable")
        for _ in range(16):
            status = process_one(self.connect,self._transport)
            if status in {"idle","retry","configuration_error"}:
                break
        if status == "configuration_error":
            self._transport = None
            self._transport_retry = time.monotonic() + 300

    def _claim_retention(self):
        # Authenticated demand only, bounded batch, no keep-alive or new worker.
        if self.env.get("MOBSTER_RIGHTS_CLAIM_RETENTION_READY","false").lower()!="true":
            return
        now=time.monotonic()
        if now<self._claim_cleanup_next:return
        self._claim_cleanup_next=now+60
        try:
            with self.connect() as db,db.cursor() as cur:
                cur.execute("SELECT mobster_rights_claim_expire()")
        except Exception:
            LOG.warning("Rights claim retention cleanup unavailable")

    def _status_retention(self):
        if self.env.get("MOBSTER_STATUS_PUSH_RETENTION_READY","false").lower()!="true":return
        now=time.monotonic()
        if now<self._status_cleanup_next:return
        self._status_cleanup_next=now+60
        try:
            with self.connect() as db,db.cursor() as cur:
                cur.execute("SELECT mobster_status_push_expire()")
        except Exception:
            LOG.warning("Status push retention unavailable")

    def _drain(self):
        try:
            self._claim_retention()
            self._status_retention()
            for producer in (drain_publication_notices,drain_live_notices):
                try:
                    for _ in range(4):
                        if not producer(self.connect):
                            break
                except Exception:
                    LOG.warning("Notification fan-out unavailable")
            try:
                self._push()
            except Exception:
                LOG.warning("Native push relay unavailable")
        finally:
            with self._lock:
                self._next = time.monotonic() + 5
                self._running = False

    def wrap(self, application):
        def handler(environ,start_response):
            # API calls wake processing, but health/readiness/assetlink probes
            # and public web crawler paths do not. SQL leases coordinate workers.
            eligible=environ.get("PATH_INFO","").startswith("/v1/") and bool(environ.get("HTTP_AUTHORIZATION"))
            response=application(environ,start_response)
            if eligible:
                self.wake()
            return response
        return handler
