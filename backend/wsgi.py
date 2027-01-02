"""Render/Gunicorn entry point for the Mobster Neon API."""
from __future__ import annotations

import json
import logging
import re
import os

import psycopg

from mobster.auth_service import PasswordAuthService
from mobster.db_pool import DatabaseConnector
from mobster.firebase_identity import FirebaseIdentityVerifier, resolve_mobster_account_id
from mobster.http_api import create_feed_app
from mobster.terabox import configure_terabox
from mobster.passkey_config import assetlinks_payload, configured_passkey_service, related_origins_payload
from mobster.phone_signup import configured_phone_signup
from mobster.email_signup import configured_email_signup
from mobster.migrations import apply_migrations, migration_status
from mobster.optional_storage import optional_upload_storage, optional_operator_review_storage
from mobster.media_delivery import NeonMediaDeliveryAdapter
from mobster.security_headers import wrap_start_response
from mobster.rate_limit import DatabaseRateLimitMiddleware
from mobster.search_gateway import SearchGateway
from mobster.video_maintenance_trigger import PATH as MAINTENANCE_PATH, VideoMaintenanceTrigger
from mobster.feed_repository import PostgresFeedRepository
from mobster.read_replica import ReadReplicaMiddleware, replica_mode


def _required_env(name: str) -> str:
    value = os.environ.get(name, "").strip()
    if not value:
        raise RuntimeError(f"Missing required environment variable: {name}")
    return value


# Validate replica admission before any potential database startup/migration.
READ_REPLICA_MODE = replica_mode(os.environ)
DATABASE_URL = _required_env("DATABASE_URL")
CURSOR_SECRET_HEX = _required_env("MOBSTER_CURSOR_SECRET_HEX")
try:
    CURSOR_SECRET = bytes.fromhex(CURSOR_SECRET_HEX)
except ValueError as exc:
    raise RuntimeError("MOBSTER_CURSOR_SECRET_HEX must be hexadecimal") from exc
if len(CURSOR_SECRET) < 32:
    raise RuntimeError("MOBSTER_CURSOR_SECRET_HEX must decode to at least 32 random bytes")


if os.environ.get("MOBSTER_APPLY_MIGRATIONS", "false").strip().lower() == "true":
    migration_database_url = _required_env("MOBSTER_MIGRATION_DATABASE_URL")
    with psycopg.connect(migration_database_url, connect_timeout=15) as migration_connection:
        applied_versions = apply_migrations(migration_connection)
    print(f"Mobster database migrations complete; newly applied versions: {applied_versions}", flush=True)


# Lazy and opt-in: no PostgreSQL pool threads or sockets before worker fork.
# Keep direct connections as the rollout fallback until the actual DSN is tested.
_pool_enabled = os.environ.get("MOBSTER_DB_POOL_ENABLED", "false").strip().lower() == "true"
connect_database = DatabaseConnector(
    DATABASE_URL, psycopg.connect, enabled=_pool_enabled,
    max_size=int(os.environ.get("MOBSTER_DB_POOL_MAX_SIZE", "6")) if _pool_enabled else 6,
)


# Mobster-owned sessions are checked first. Firebase ID tokens remain a
# compatibility path while the Android client migrates to Mobster sessions.
password_auth = PasswordAuthService()
from mobster.factor_login import FactorUnavailable, configured_factor_login, active_consumer_factor
try:
    factor_login = configured_factor_login(os.environ)
except FactorUnavailable:
    logging.getLogger(__name__).error("Authenticator key custody unavailable")
    factor_login = None
from mobster.factor_management import ConsumerFactorManagement
factor_management = ConsumerFactorManagement(
    factor_login.store if factor_login else None,
    enrollment_ready=os.environ.get("MOBSTER_FACTOR_ENROLLMENT_READY","false").strip().lower()=="true")
legacy_project = os.environ.get("FIREBASE_PROJECT_ID", "").strip()
firebase_identity = FirebaseIdentityVerifier(legacy_project) if legacy_project else None
# Independent compatibility switches. Preserve existing deployments by default;
# after migration, ordinary Firebase bearer access can be disabled while
# existing-account transfer remains explicitly available.
legacy_bearer_enabled = os.environ.get("MOBSTER_LEGACY_BEARER_ENABLED", "true").strip().lower() == "true"
legacy_migration_enabled = os.environ.get("MOBSTER_LEGACY_MIGRATION_ENABLED", "true").strip().lower() == "true"
email_signup_required = os.environ.get("MOBSTER_REQUIRE_EMAIL_SIGNUP", "false").strip().lower() == "true"
phone_signup_required = not email_signup_required and os.environ.get("MOBSTER_REQUIRE_PHONE_SIGNUP", "false").strip().lower() == "true"
phone_signup_service = configured_phone_signup(os.environ) if phone_signup_required else None
email_signup_service = configured_email_signup(os.environ)


def authenticate_bearer(token: str):
    connection = connect_database()
    try:
        account_id = password_auth.authenticate_access_token(connection, token)
        if account_id:
            connection.commit()
            return account_id
        connection.rollback()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()

    if not firebase_identity or not legacy_bearer_enabled:
        return None
    firebase_uid, display_name = firebase_identity.verify(token)
    connection = connect_database()
    try:
        account_id = resolve_mobster_account_id(connection, firebase_uid, display_name,
                                                       allow_create=not (email_signup_required or phone_signup_required))
        with connection.cursor() as cursor:
            cursor.execute("SELECT migrated_at FROM mobster_firebase_identity WHERE account_id = %s", (account_id,))
            if cursor.fetchone()[0] is not None or active_consumer_factor(cursor,account_id):
                return None
        connection.commit()
        return account_id
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def verify_migration(connection, token):
    if not firebase_identity or not legacy_migration_enabled:
        raise PermissionError("legacy account verification unavailable")
    try:
        uid, display_name = firebase_identity.verify(token, require_recent=True)
        account_id = resolve_mobster_account_id(connection, uid, display_name,
                                          allow_create=not (email_signup_required or phone_signup_required))
        with connection.cursor() as cursor:
            if active_consumer_factor(cursor,account_id):
                raise PermissionError("authenticator sign-in required")
        return account_id
    except ValueError as exc:
        raise PermissionError("verify your existing account again") from exc


try:
    passkey_auth = configured_passkey_service(os.environ)
except (ValueError, RuntimeError) as exc:
    logging.getLogger(__name__).error("Passkey configuration is invalid: %s", exc)
    passkey_auth = None
upload_storage = optional_upload_storage()
from mobster.public_topic_cache import configured_public_topic_cache
api = create_feed_app(
    connection_factory=connect_database,
    cursor_secret=CURSOR_SECRET,
    authenticate_bearer=authenticate_bearer,
    upload_storage=upload_storage,
    media_delivery=NeonMediaDeliveryAdapter(upload_storage) if upload_storage else None,
    auth_service=password_auth,
    passkey_service=passkey_auth,
    verify_migration=verify_migration,
    phone_signup_required=phone_signup_required,
    phone_signup_service=phone_signup_service,
    email_signup_required=email_signup_required,
    email_signup_service=email_signup_service,
    factor_login=factor_login,
    factor_management=factor_management,
    public_topic_cache=configured_public_topic_cache(os.environ, CURSOR_SECRET),
)


configure_terabox(api)


class PrefixAndHealthMiddleware:
    """Expose the versioned API and dependency readiness endpoints."""

    def __init__(self, application, maintenance=None):
        self.application = application
        self.maintenance = maintenance

    def __call__(self, environ, start_response):
        start_response = wrap_start_response(start_response)
        path = environ.get("PATH_INFO", "")
        if path == MAINTENANCE_PATH and self.maintenance is not None:
            return self.maintenance(environ, start_response)
        if path == "/.well-known/webauthn":
            if environ.get("REQUEST_METHOD") != "GET":
                start_response("405 Method Not Allowed", [("Allow", "GET"), ("Content-Length", "0")])
                return [b""]
            payload = related_origins_payload(passkey_auth)
            if payload is None:
                start_response("404 Not Found", [("Content-Length", "0")])
                return [b""]
            body = json.dumps(payload).encode()
            start_response("200 OK", [("Content-Type", "application/json"),
                                      ("Cache-Control", "no-store"), ("Content-Length", str(len(body)))])
            return [body]
        if path == "/.well-known/assetlinks.json":
            try:
                payload = assetlinks_payload(os.environ) if passkey_auth is not None else None
            except ValueError:
                payload = None
            if payload is None:
                start_response("404 Not Found", [("Content-Length", "0")])
                return [b""]
            body = json.dumps(payload).encode()
            start_response("200 OK", [("Content-Type", "application/json"), ("Content-Length", str(len(body)))])
            return [body]
        share = re.fullmatch(r"/post/([a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12})", path)
        if share and environ.get("REQUEST_METHOD") == "GET":
            # The landing page contains no personal data or delivery grants.
            body = (f'<!doctype html><meta name="viewport" content="width=device-width">'
                    f'<title>Mobster</title><main><h1>Mobster</h1>'
                    f'<a href="mobster://post/{share.group(1)}">Open post in Mobster</a>'
                    f'<p>Sign in to view this post.</p></main>').encode()
            start_response("200 OK", [("Content-Type", "text/html; charset=utf-8"),
                                     ("Content-Security-Policy", "default-src 'none'"),
                                     ("Content-Length", str(len(body)))])
            return [body]
        if path == "/health":
            body = b'{"status":"ok"}'
            start_response("200 OK", [
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
            ])
            return [body]
        if path == "/ready":
            schema_ready = False
            database_ready = False
            role_ready = False
            try:
                with connect_database() as connection:
                    with connection.cursor() as cursor:
                        cursor.execute("SET TRANSACTION READ ONLY")
                        cursor.execute("SELECT 1")
                        database_ready = cursor.fetchone() == (1,)
                    schema_ready = migration_status(connection)["ready"]
                    if schema_ready:
                        from mobster.runtime_preflight import inspect_runtime
                        with connection.cursor() as cursor:
                            role_ready = inspect_runtime(cursor)["ready"]
            except Exception:
                database_ready = False
            storage_ready = False
            if upload_storage is not None:
                try:
                    upload_storage.client.head_bucket(Bucket=upload_storage.bucket)
                    storage_ready = True
                except Exception:
                    storage_ready = False
            from mobster.runtime_preflight import readiness_result
            status, payload = readiness_result(
                database=database_ready, schema=schema_ready, storage=storage_ready,
                passkeys=passkey_auth is not None, restricted_role=role_ready,
                require_restricted_role=os.environ.get(
                    "MOBSTER_REQUIRE_RESTRICTED_RUNTIME", "false").strip().lower() == "true",
            )
            body = json.dumps(payload, separators=(",", ":")).encode("utf-8")
            start_response(status, [
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
            ])
            return [body]

        if path == "/v1":
            environ = environ.copy()
            environ["PATH_INFO"] = "/"
        elif path.startswith("/v1/"):
            environ = environ.copy()
            environ["PATH_INFO"] = path[3:]
        else:
            body = b'{"error":"not_found"}'
            start_response("404 Not Found", [
                ("Content-Type", "application/json; charset=utf-8"),
                ("Content-Length", str(len(body))),
                ("Cache-Control", "no-store"),
            ])
            return [body]
        return self.application(environ, start_response)


def load_search_profile(account_id):
    with connect_database() as db:
        with db.cursor() as cur:
            cur.execute("SET TRANSACTION READ ONLY")
            cur.execute("SET LOCAL statement_timeout='1500ms'")
        profile,catalogue=PostgresFeedRepository(db,CURSOR_SECRET).provider_ranking_profile(account_id)
        from mobster.video_search_history import read_history
        history=read_history(db,account_id)
        profile["searched_queries"]=history["queries"]
        return profile,catalogue


from mobster.video_semantic_search import configured as configured_semantic_search

from mobster.video_demand import Discovery

semantic_search = configured_semantic_search()
discovery = Discovery(connect_database, CURSOR_SECRET, public_index=True, semantic=semantic_search)
search_api = SearchGateway(api, discovery=discovery, semantic=semantic_search, authenticate_bearer=authenticate_bearer,
                           profile_loader=load_search_profile, enabled=os.environ.get("MOBSTER_SEARCH_GATEWAY_ENABLED", "false").strip().lower() == "true",
                           index_connection_factory=connect_database, cursor_secret=CURSOR_SECRET,
                           public_index=True, live_wait=True,
                           vector_enabled=os.environ.get("MOBSTER_VIDEO_VECTOR_SEARCH_ENABLED","false").strip().lower()=="true",
                           rust_enabled=os.environ.get("MOBSTER_RUST_VIDEO_SEARCH_ENABLED","false").strip().lower()=="true")
maintenance = VideoMaintenanceTrigger(discovery.schedule_maintenance,
                                      os.getenv("MOBSTER_VIDEO_MAINTENANCE_TOKEN_HEX"),
                                      enabled=search_api.enabled)
from mobster.operator_http import OperatorHttp, configured_operator
from mobster.consumer_moderation import ConsumerModerationHttp
from mobster.consumer_rights_claims import ConsumerRightsClaimsHttp
from mobster.consumer_status_push import ConsumerStatusPushHttp
consumer_notice_api=ConsumerModerationHttp(search_api,connect_database,os.environ.get("MOBSTER_MODERATION_NOTICE_READY","false").lower()=="true")
from mobster.operator_domain import OperatorDomainMiddleware, operator_association
operator_domain_association = operator_association(os.environ, passkey_auth)
operator_sessions = configured_operator(os.environ, passkey_auth) if operator_domain_association else None
claim_access=os.environ.get("MOBSTER_RIGHTS_CLAIM_READY","false").lower()=="true"
claim_submit=(claim_access and operator_sessions is not None
    and os.environ.get("MOBSTER_OPERATOR_CLAIM_REVIEW_READY","false").lower()=="true"
    and os.environ.get("MOBSTER_RIGHTS_CLAIM_RETENTION_READY","false").lower()=="true")
consumer_rights_api=ConsumerRightsClaimsHttp(consumer_notice_api,connect_database,claim_access,submit_ready=claim_submit)
consumer_status_api=ConsumerStatusPushHttp(consumer_rights_api,connect_database,os.environ.get("MOBSTER_STATUS_PUSH_READY","false").lower()=="true")
operator_api = OperatorHttp(consumer_status_api, connect_database, operator_sessions,
                            media_storage=optional_operator_review_storage() if operator_sessions else None)
app = PrefixAndHealthMiddleware(DatabaseRateLimitMiddleware(operator_api, connect_database, CURSOR_SECRET),
                                maintenance=maintenance)

# Only the primary schedules demand-driven relays and background drains.
if not READ_REPLICA_MODE:
    # WSGI does not start the ASGI notification fan-out drainer.
    from mobster.notification_relay import NotificationRelay
    app = NotificationRelay(connect_database).wrap(app)

    # Free, demand-driven upload staging maintenance. Heavy scanning remains separate.
    from mobster.upload_maintenance_relay import UploadMaintenanceRelay
    app = UploadMaintenanceRelay(connect_database, upload_storage).wrap(app)

    # Opt-in, expiring operator-only external scan bridge; never a user endpoint.
    from mobster.remote_upload_worker import RemoteUploadWorker
    app = RemoteUploadWorker(connect_database, upload_storage).wrap(app)

    # Optional bounded poster generation for free deployments without a dedicated worker.
    from mobster.video_thumbnail_relay import VideoThumbnailRelay
    app = VideoThumbnailRelay(connect_database, upload_storage).wrap(app)

    # Cleanup does not require a paid dedicated worker; explicit relay and trigger
    # remain off until configured. Admission and provider verification stay separate.
    from mobster.ephemeral_maintenance_relay import EphemeralMaintenanceRelay
    app = EphemeralMaintenanceRelay(connect_database).wrap(app)

# Public Admin association and host boundary before any database-backed relay.
app = OperatorDomainMiddleware(app, operator_domain_association)

# Local, bounded aggregate telemetry; no database calls or identifiers.
if os.environ.get("MOBSTER_ROUTE_LATENCY_ENABLED", "false").strip().lower() == "true":
    from mobster.route_latency import RouteLatencyMiddleware
    app = RouteLatencyMiddleware(app)

# Optional, bounded local OpenTelemetry traces; no remote collector or raw inputs.
from mobster.privacy_tracing import configure_private_tracing
app = configure_private_tracing(app, os.environ)
if READ_REPLICA_MODE:
    app = ReadReplicaMiddleware(app)
