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
        self._pending = False
        self._timer = None
        self._timer_due = 0.0
        self._transport = None
        self._transport_retry = 0.0

    def _schedule_locked(self, delay):
        # Only one daemon timer; it represents already-enqueued work or a real
        # authenticated demand, not a recurring keep-alive.
        delay = max(0.0, float(delay))
        due = time.monotonic() + delay
        if self._timer is not None and self._timer_due <= due:
            return
        if self._timer is not None:
            self._timer.cancel()
        def fire():
            with self._lock:
                if self._timer is not timer:
                    return
                self._timer = None
                self._pending = True
                self._start_locked()
        timer = threading.Timer(delay, fire)
        timer.daemon = True
        self._timer, self._timer_due = timer, due
        timer.start()

    def _start_locked(self):
        if self._running:
            return
        wait = self._next - time.monotonic()
        if wait > 0:
            self._schedule_locked(wait)
            return
        if self._timer is not None:
            self._timer.cancel()
            self._timer = None
        self._pending = False
        self._running = True
        try:
            threading.Thread(target=self._drain, name="mobster-notification-relay", daemon=True).start()
        except Exception:
            self._running = False
            self._next = time.monotonic() + 10

    def wake(self):
        # Never lose a notification-producing request because an earlier
        # request is being drained or has just entered its cooldown.
        with self._lock:
            self._pending = True
            self._start_locked()

    def _pending_delay(self):
        """The next real queued event's due time, or None for an empty queue."""
        push = "NULL"
        if self.env.get("MOBSTER_NATIVE_PUSH_DELIVERY_ENABLED", "false").lower() == "true":
            push = """(SELECT EXTRACT(EPOCH FROM
                (MIN(GREATEST(available_at,COALESCE(lease_until,available_at)))-clock_timestamp()))
                FROM mobster_push_outbox WHERE outcome IS NULL AND attempts<5
                AND expires_at>clock_timestamp() AND available_at<expires_at)"""
        try:
            db = self.connect()
            try:
                with db.cursor() as cur:
                    cur.execute("""SELECT EXTRACT(EPOCH FROM (MIN(ready)-clock_timestamp())), """+push+""" FROM (
                      SELECT MIN(CASE WHEN c.source_type='social_post' THEN j.admitted_at
                           ELSE j.admitted_at+interval '2 minutes' END) AS ready
                      FROM mobster_publication_notice_job j JOIN content_item c ON c.content_id=j.content_id
                      WHERE j.completed_at IS NULL
                      UNION ALL SELECT MIN(admitted_at) FROM mobster_live_notice_job WHERE completed_at IS NULL
                    ) due""")
                    row = cur.fetchone()
                db.rollback()
            finally:
                db.close()
            if row:
                producer_delay, push_delay = row
                delays = []
                if producer_delay is not None:
                    delays.append(max(5.0,float(producer_delay)))
                if push_delay is not None:
                    delays.append(max(5.0,float(push_delay),self._transport_retry-time.monotonic()))
                if delays:
                    return min(900.0,min(delays))
        except Exception:
            LOG.warning("Notification pending schedule unavailable")
        return None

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
        for _ in range(16):
            status = process_one(self.connect,self._transport)
            if status in {"idle","retry","configuration_error"}:
                break
        if status == "configuration_error":
            self._transport = None
            self._transport_retry = time.monotonic() + 300

    def _drain(self):
        try:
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
            next_due = self._pending_delay()
            with self._lock:
                self._next = time.monotonic() + 5
                self._running = False
                if self._pending:
                    self._schedule_locked(5)
                elif next_due is not None:
                    self._schedule_locked(next_due)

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
