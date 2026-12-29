"""Dedicated Render background-worker entrypoint for upload safety jobs.

Deploy as a separate Docker Background Worker using the repository-root
`Dockerfile.worker` and root build context. Configure trusted adapter factories using
`module.path:factory_name`; the factories must return objects implementing
`scan(storage, object_key, expected_sha256)` and
`extract(storage, object_key, expected_sha256, mime_type)`.

ClamAV and FFprobe are the built-in defaults. ClamAV signatures refresh on startup and every six hours; missing tools or signatures fail closed.
"""
from __future__ import annotations

import argparse
import getpass
import importlib
import logging
import os
import signal
import shutil
import subprocess
import time
from pathlib import Path
from threading import Event, Thread

import psycopg

try:
    from mobster.neon_object_storage import NeonObjectStorage
    from mobster.upload_outbox_worker import UploadOutboxWorker
    from mobster.storage_lifecycle import run_staging_maintenance
    from mobster.comment_media_cleanup import cleanup_comment_media
    from mobster.video_thumbnail import process_one as process_thumbnail, cleanup_one as cleanup_thumbnail, DEFAULT_SOURCE_LIMIT
    from mobster.hls_package_storage import process_one as process_hls, cleanup_one as cleanup_hls
    from mobster.video_rendition import process_one as process_rendition, cleanup_one as cleanup_rendition
    from mobster.video_caption import process_one as process_caption, configured as caption_runtime, configured_terabox as caption_terabox
    from mobster.native_live_chat_reports import cleanup_chat
    from mobster.native_live_control import cleanup_ephemeral
    from mobster.worker_readiness import check_worker_dependencies, tools_ready
    from mobster.upload_safety_adapters import create_clamav_scanner, create_ffprobe_extractor
except ModuleNotFoundError:
    from backend.mobster.neon_object_storage import NeonObjectStorage
    from backend.mobster.upload_outbox_worker import UploadOutboxWorker
    from backend.mobster.storage_lifecycle import run_staging_maintenance
    from backend.mobster.comment_media_cleanup import cleanup_comment_media
    from backend.mobster.video_thumbnail import process_one as process_thumbnail, cleanup_one as cleanup_thumbnail, DEFAULT_SOURCE_LIMIT
    from backend.mobster.hls_package_storage import process_one as process_hls, cleanup_one as cleanup_hls
    from backend.mobster.video_rendition import process_one as process_rendition, cleanup_one as cleanup_rendition
    from backend.mobster.video_caption import process_one as process_caption, configured as caption_runtime, configured_terabox as caption_terabox
    from backend.mobster.native_live_chat_reports import cleanup_chat
    from backend.mobster.native_live_control import cleanup_ephemeral
    from backend.mobster.worker_readiness import check_worker_dependencies, tools_ready
    from backend.mobster.upload_safety_adapters import create_clamav_scanner, create_ffprobe_extractor


logging.basicConfig(
    level=os.environ.get("MOBSTER_WORKER_LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(message)s",
)
logger = logging.getLogger("mobster.upload_worker")
shutdown = Event()


def _adapter_from_environment(variable: str, method: str):
    spec = os.environ.get(variable, "").strip()
    if not spec:
        logger.warning("%s is not configured; corresponding jobs will remain pending", variable)
        return None
    module_name, separator, attribute = spec.partition(":")
    if not separator or not module_name or not attribute:
        raise RuntimeError(f"{variable} must use module.path:factory_name syntax")
    factory = getattr(importlib.import_module(module_name), attribute, None)
    if not callable(factory):
        raise RuntimeError(f"{variable} does not identify a callable factory")
    adapter = factory()
    if not callable(getattr(adapter, method, None)):
        raise RuntimeError(f"{variable} factory must return an adapter with {method}()")
    return adapter


def _refresh_clamav_signatures() -> None:
    database_dir = Path(os.environ.get('MOBSTER_CLAMAV_DATABASE_DIR', '/tmp/mobster-clamav'))
    database_dir.mkdir(parents=True, exist_ok=True)
    executable = os.environ.get('MOBSTER_FRESHCLAM_BIN', 'freshclam')
    if not shutil.which(executable):
        logger.error('freshclam binary is missing; ClamAV scanning will remain fail-closed')
        return
    config_path = database_dir / 'freshclam.conf'
    config_path.write_text(chr(10).join([
        'DatabaseDirectory ' + str(database_dir),
        'DatabaseOwner ' + getpass.getuser(),
        'DatabaseMirror database.clamav.net',
        'Checks 24',
        'Foreground yes',
    ]) + chr(10), encoding='utf-8')
    try:
        result = subprocess.run([executable, '--stdout', '--config-file', str(config_path)],
                               capture_output=True, text=True, timeout=900, check=False)
        if result.returncode == 0:
            logger.info('ClamAV signature update completed')
        else:
            logger.error('ClamAV signature update failed (exit=%s): %s',
                         result.returncode, (result.stderr or result.stdout)[-1000:])
    except Exception:
        logger.exception('ClamAV signature update failed')


def _signature_refresh_loop():
    while not shutdown.is_set():
        shutdown.wait(6 * 60 * 60)
        if not shutdown.is_set():
            _refresh_clamav_signatures()

def main() -> None:
    parser = argparse.ArgumentParser(description="Mobster upload verification worker")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--check", action="store_true", help="Check dependencies without claiming jobs")
    mode.add_argument("--drain", action="store_true", help="Process ready jobs and exit on idle")
    parser.add_argument("--max-cycles", type=int, default=100, help="Maximum drain cycles")
    args = parser.parse_args()
    if not 1 <= args.max_cycles <= 1000:
        parser.error("--max-cycles must be between 1 and 1000")
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if not database_url:
        raise RuntimeError("DATABASE_URL is required")
    storage = NeonObjectStorage.from_environment()
    if storage is None:
        raise RuntimeError("Neon object storage is not configured")

    # Do not claim jobs or spend their retry budgets on a misconfigured host.
    with psycopg.connect(database_url, connect_timeout=10) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        dependencies = check_worker_dependencies(connection, storage)
    if not dependencies["ready"]:
        raise RuntimeError("Upload worker schema or storage preflight failed")

    # Check mode is read-only and does not download signatures.
    if not args.check:
        _refresh_clamav_signatures()
    scanner = (_adapter_from_environment('MOBSTER_UPLOAD_SCANNER_FACTORY', 'scan')
               if os.environ.get('MOBSTER_UPLOAD_SCANNER_FACTORY', '').strip()
               else create_clamav_scanner())
    extractor = (_adapter_from_environment('MOBSTER_METADATA_EXTRACTOR_FACTORY', 'extract')
                 if os.environ.get('MOBSTER_METADATA_EXTRACTOR_FACTORY', '').strip()
                 else create_ffprobe_extractor())
    if args.check:
        if not tools_ready(scanner, extractor):
            raise RuntimeError("Upload tools or fresh ClamAV signatures unavailable")
        logger.info("Upload worker preflight passed; no jobs claimed")
        return
    if args.drain and not tools_ready(scanner, extractor):
        raise RuntimeError("Upload tools or fresh ClamAV signatures unavailable")
    if not args.drain:
        Thread(target=_signature_refresh_loop, name='clamav-signature-refresh', daemon=True).start()

    worker = UploadOutboxWorker(
        connection_factory=lambda: psycopg.connect(database_url, connect_timeout=10),
        storage=storage,
        scanner=scanner,
        metadata_extractor=extractor,
        worker_id=os.environ.get("MOBSTER_UPLOAD_WORKER_ID") or None,
        lease_seconds=int(os.environ.get("MOBSTER_UPLOAD_WORKER_LEASE_SECONDS", "120")),
        max_attempts=int(os.environ.get("MOBSTER_UPLOAD_WORKER_MAX_ATTEMPTS", "8")),
    )

    def request_shutdown(signum, _frame):
        logger.info("Received signal %s; stopping after current job", signum)
        shutdown.set()

    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)
    logger.info(
        "Upload worker started; scanner=%s metadata_extractor=%s",
        "configured" if scanner else "missing",
        "configured" if extractor else "missing",
    )

    def caption_loop(runtime, cloud):
        # Independent maintenance lane; transcription must not stall safety jobs.
        while not shutdown.is_set():
            try:
                with psycopg.connect(database_url, connect_timeout=10) as caption_connection:
                    caption_connection.execute("SET LOCAL statement_timeout = '15s'")
                    processed = process_caption(caption_connection, storage, runtime, terabox=cloud,
                                                should_stop=shutdown.is_set)
                    logger.info("Video caption maintenance: processed=%s", processed)
            except Exception:
                logger.exception("Video caption maintenance failed")
            shutdown.wait(60)

    if not args.drain and os.environ.get("MOBSTER_ENABLE_VIDEO_CAPTIONS", "false").lower() == "true":
        runtime = caption_runtime()
        if runtime is None:
            logger.warning("Caption worker disabled: local multilingual model or binaries unavailable")
        else:
            try:
                cloud = caption_terabox(lambda: psycopg.connect(database_url, connect_timeout=10))
            except Exception:
                logger.warning("Creator caption processing unavailable; platform captions remain enabled")
                cloud = None
            Thread(target=caption_loop, args=(runtime, cloud), name="video-captions", daemon=True).start()

    def rendition_loop(generate, cleanup, generate_hls, clean_hls):
        while not shutdown.is_set():
            try:
                if cleanup:
                    with psycopg.connect(database_url, connect_timeout=10) as db:
                        logger.info("Video rendition cleanup: %s", cleanup_rendition(db, storage))
                if clean_hls and not shutdown.is_set():
                    with psycopg.connect(database_url, connect_timeout=10) as db:
                        logger.info("HLS cleanup: %s", cleanup_hls(db, storage))
                if generate and not shutdown.is_set():
                    with psycopg.connect(database_url, connect_timeout=10) as db:
                        logger.info("Video rendition maintenance: processed=%s", process_rendition(db, storage))
                if generate_hls and not shutdown.is_set():
                    with psycopg.connect(database_url, connect_timeout=10) as db:
                        logger.info("HLS package maintenance: processed=%s", process_hls(db, storage, should_stop=shutdown.is_set))
            except Exception:
                logger.exception("Video rendition maintenance failed")
            shutdown.wait(60)

    generate_renditions = os.getenv("MOBSTER_ENABLE_VIDEO_RENDITIONS", "false").lower() == "true"
    clean_renditions = os.getenv("MOBSTER_ENABLE_VIDEO_RENDITION_CLEANUP", "false").lower() == "true"
    generate_hls = os.getenv("MOBSTER_ENABLE_HLS_PACKAGING", "false").lower() == "true"
    clean_hls = os.getenv("MOBSTER_ENABLE_HLS_CLEANUP", "false").lower() == "true"
    if not args.drain and (generate_renditions or clean_renditions or generate_hls or clean_hls):
        Thread(target=rendition_loop, args=(generate_renditions,clean_renditions,generate_hls,clean_hls),
               name="video-renditions", daemon=True).start()

    # Explicit operator opt-in: existing media is never swept by this job.
    cleanup_enabled = os.environ.get("MOBSTER_ENABLE_STAGING_CLEANUP", "false").lower() == "true"
    next_social_cleanup = 0.0
    next_cleanup = 0.0
    comment_cleanup_enabled = os.environ.get("MOBSTER_ENABLE_COMMENT_MEDIA_CLEANUP", "false").lower() == "true"
    next_comment_cleanup = 0.0
    thumbnail_enabled = os.environ.get("MOBSTER_ENABLE_VIDEO_THUMBNAILS", "false").lower() == "true"
    next_thumbnail = 0.0
    thumbnail_cleanup_enabled = os.environ.get("MOBSTER_ENABLE_VIDEO_THUMBNAIL_CLEANUP", "false").lower() == "true"
    next_thumbnail_cleanup = 0.0
    pulse_cleanup_enabled = os.environ.get("MOBSTER_ENABLE_PULSE_CLEANUP", "false").lower() == "true"
    next_pulse_cleanup = 0.0
    chat_cleanup_enabled = os.environ.get("MOBSTER_ENABLE_LIVE_CHAT_CLEANUP", "false").lower() == "true"
    next_chat_cleanup = 0.0
    last_tool_warning = -3600.0
    drain_cycles = 0
    next_ephemeral_cleanup = 0.0
    while not shutdown.is_set():
        if not args.drain and time.monotonic() >= next_ephemeral_cleanup:
            next_ephemeral_cleanup = time.monotonic() + 60
            try:
                with psycopg.connect(database_url, connect_timeout=10) as ephemeral_connection:
                    ephemeral_connection.execute("SET LOCAL statement_timeout = '5s'")
                    cleanup_ephemeral(ephemeral_connection)
            except Exception:
                logger.exception("Ephemeral live metadata cleanup failed")
        if os.getenv("MOBSTER_EPHEMERAL_CLEANUP_ENABLED") == "true" and time.monotonic() >= next_social_cleanup:
            next_social_cleanup = time.monotonic() + 60
            try:
                if __package__:
                    from .mobster.ephemeral_reconciliation import reconcile
                else:
                    from mobster.ephemeral_reconciliation import reconcile
                with psycopg.connect(database_url, connect_timeout=10) as social_db:
                    social_db.execute("SET LOCAL statement_timeout='5s'")
                    reconcile(social_db,budget_factory=lambda: psycopg.connect(database_url,connect_timeout=10))
            except Exception:
                logger.exception("Temporary resource cleanup failed")
        if not args.drain and pulse_cleanup_enabled and time.monotonic() >= next_pulse_cleanup:
            next_pulse_cleanup = time.monotonic() + 60
            try:
                try:
                    from mobster.native_pulse import cleanup as cleanup_pulse
                except ModuleNotFoundError:
                    from backend.mobster.native_pulse import cleanup as cleanup_pulse
                with psycopg.connect(database_url, connect_timeout=10) as pulse_connection:
                    pulse_connection.execute("SET LOCAL statement_timeout = '5s'")
                    logger.info("Pulse transient cleanup: %s", cleanup_pulse(pulse_connection))
            except Exception:
                logger.exception("Pulse cleanup failed")
        if not args.drain and chat_cleanup_enabled and time.monotonic() >= next_chat_cleanup:
            next_chat_cleanup = time.monotonic() + 600
            try:
                with psycopg.connect(database_url, connect_timeout=10) as chat_connection:
                    chat_connection.execute("SET LOCAL statement_timeout = '5s'")
                    result = cleanup_chat(chat_connection)
                    logger.info("Live chat retention cleanup: %s", result)
            except Exception:
                logger.exception("Live chat retention cleanup failed")
        if not args.drain and comment_cleanup_enabled and time.monotonic() >= next_comment_cleanup:
            next_comment_cleanup = time.monotonic() + 3600
            try:
                with psycopg.connect(database_url, connect_timeout=10) as comment_connection:
                    result = cleanup_comment_media(comment_connection, storage)
                    logger.info("Comment media cleanup: %s", result)
            except Exception:
                logger.exception("Comment media cleanup failed; reservations retained")
        if not args.drain and thumbnail_cleanup_enabled and time.monotonic() >= next_thumbnail_cleanup:
            next_thumbnail_cleanup = time.monotonic() + 60
            try:
                with psycopg.connect(database_url, connect_timeout=10) as poster_cleanup_connection:
                    result = cleanup_thumbnail(poster_cleanup_connection, storage)
                    logger.info("Video poster cleanup: %s", result)
            except Exception:
                logger.exception("Video poster cleanup failed; reservation retained")
        if not args.drain and thumbnail_enabled and time.monotonic() >= next_thumbnail:
            next_thumbnail = time.monotonic() + 60
            try:
                with psycopg.connect(database_url, connect_timeout=10) as thumbnail_connection:
                    processed = process_thumbnail(thumbnail_connection, storage,
                        source_limit=int(os.environ.get("MOBSTER_THUMBNAIL_SOURCE_LIMIT_BYTES",
                                                       str(DEFAULT_SOURCE_LIMIT))))
                    logger.info("Video poster maintenance: processed=%s", processed)
            except Exception:
                logger.exception("Video poster maintenance failed")
        # Storage lifecycle is independent of CPU-heavy scanning availability.
        if not args.drain and cleanup_enabled and time.monotonic() >= next_cleanup:
            next_cleanup = time.monotonic() + 3600
            try:
                with psycopg.connect(database_url, connect_timeout=10) as cleanup_connection:
                    result = run_staging_maintenance(cleanup_connection, storage)
                    logger.info("Abandoned staging cleanup: %s", result)
            except Exception:
                logger.exception("Staging cleanup failed; reservations retained")
        if not tools_ready(scanner, extractor):
            if time.monotonic() - last_tool_warning >= 300:
                logger.warning("Upload tools unavailable; waiting without claiming jobs")
                last_tool_warning = time.monotonic()
            if args.drain:
                raise RuntimeError("Upload tools became unavailable during drain")
            shutdown.wait(60)
            continue
        try:
            result = worker.run_once()
            did_work = any(
                isinstance(value, dict) and value.get("processed")
                for value in result.values()
            )
            if did_work:
                logger.info("Processed upload outbox work: %s", result)
            if args.drain:
                drain_cycles += 1
                if not did_work or drain_cycles >= args.max_cycles:
                    logger.info("Drain finished: cycles=%s ready_work=%s", drain_cycles, did_work)
                    break
            elif not did_work:
                shutdown.wait(10)
        except Exception:
            logger.exception("Upload outbox cycle failed")
            if args.drain:
                raise
            shutdown.wait(5)

    logger.info("Upload worker stopped")


if __name__ == "__main__":
    main()
