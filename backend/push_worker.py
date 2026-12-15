"""Optional dedicated native push dispatcher. Disabled by default.

Run with python -m backend.push_worker from the repository root.
This entry point does not provision a service, activate billing or run migrations.
"""
import argparse
import logging
import os
import signal
import time
from threading import Event

from backend.mobster.push_outbox import process_one, cleanup
from backend.mobster.push_transport import FcmTransport


def main():
    parser=argparse.ArgumentParser(description="Mobster native notification dispatcher")
    parser.add_argument("--drain",action="store_true",help="Exit on idle or after a bounded batch")
    args=parser.parse_args()
    if os.getenv("MOBSTER_NATIVE_PUSH_DELIVERY_ENABLED","false").lower()!="true":
        raise SystemExit("Native push delivery is disabled")
    import psycopg
    database=os.environ["DATABASE_URL"]
    transport=FcmTransport.from_adc(os.environ["MOBSTER_FCM_PROJECT_ID"])
    connect=lambda: psycopg.connect(database,connect_timeout=10)
    with connect() as db:
        if not db.execute("SELECT to_regclass('mobster_push_outbox') IS NOT NULL").fetchone()[0]:
            raise SystemExit("Native push outbox migration is missing")
    stop=Event()
    for sig in (signal.SIGTERM,signal.SIGINT):
        signal.signal(sig,lambda *_:stop.set())
    logger=logging.getLogger("mobster.push")
    logging.basicConfig(level=logging.INFO)
    next_cleanup=0.0
    cycles=0
    while not stop.is_set():
        try:
            if time.monotonic()>=next_cleanup:
                with connect() as db:
                    cleanup(db)
                next_cleanup=time.monotonic()+3600
            status=process_one(connect,transport)
            cycles+=1
            if status=="configuration_error":
                logger.warning("Push provider configuration unavailable")
                if args.drain:
                    return
                stop.wait(300)
            elif status=="idle":
                if args.drain:
                    return
                stop.wait(2)
            elif status=="retry":
                # Avoid hammering the provider during a transient outage.
                stop.wait(1)
            if args.drain and cycles>=100:
                return
        except Exception:
            # Avoid exposing registration tokens, DSNs or credential exceptions.
            logger.error("Push dispatcher iteration failed; lease recovery will retry")
            if args.drain:
                raise SystemExit(1)
            stop.wait(10)


if __name__=="__main__":
    main()
