"""Resume the existing durable discovery worker when Gunicorn boots.

Render invokes `cd backend && gunicorn ... wsgi:app`, so this config is loaded
automatically. No keepalive, cron, new worker instance, or provider bypass.
Only the serving worker process may start background work.
"""
import sys


def post_worker_init(worker):
    module = sys.modules.get("wsgi")
    if module is None or not module.search_api.enabled:
        return
    try:
        module.discovery.start()
        worker.log.info("Video maintenance resumed on worker startup")
    except Exception as error:
        # Ordinary successful home/search requests still retry lazy startup.
        worker.log.warning("Video maintenance startup deferred=%s", type(error).__name__)


def worker_exit(server, worker):
    module = sys.modules.get("wsgi")
    if module is not None:
        # Stop scheduling before Python tears down ThreadPoolExecutor. Leave
        # any interrupted durable leases to their normal expiry/recovery.
        module.discovery.request_stop()
