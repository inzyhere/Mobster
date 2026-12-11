"""Read-only native Live rehearsal preflight; never applies migrations or starts services."""
import argparse
import json
import os
from .migrations import migration_status
from .live_media_pilot import origin, room_id

FLAGS = (
    "MOBSTER_NATIVE_LIVE_ENABLED",
    "MOBSTER_NATIVE_LIVE_CONTROL_ENABLED",
    "MOBSTER_NATIVE_LIVE_GRANTS_ENABLED",
    "MOBSTER_NATIVE_LIVE_PLAYBACK_ENABLED",
    "MOBSTER_NATIVE_LIVE_CHAT_ENABLED",
    "MOBSTER_NATIVE_CAMERA_PUBLISHER_ENABLED",
    "MOBSTER_LIVE_PUBLISHER_GUARD_ENABLED",
    "MOBSTER_LIVE_PUBLISHER_TLS_ENABLED",
    "MOBSTER_LIVE_HLS_EDGE_ENABLED",
)
SECRET_NAMES = (
    "MOBSTER_LIVE_PREVIEW_PASSWORD", "MOBSTER_LIVE_OBSERVER_PASSWORD",
    "MOBSTER_LIVE_AUTH_CALLBACK_SECRET", "MOBSTER_NATIVE_LIVE_EDGE_TOKEN",
    "MOBSTER_NATIVE_LIVE_INGEST_TOKEN",
)

def configuration(env):
    # Consolidated nonproduction rehearsal environment; no secret values emitted.
    checks = {name: env.get(name) == "true" for name in FLAGS}
    room = env.get("MOBSTER_LIVE_ROOM_ID", "")
    try:
        room_id(room)
        checks["canonical_room"] = True
    except (ValueError, TypeError):
        checks["canonical_room"] = False
    checks["matching_room_ids"] = checks["canonical_room"] and all(
        env.get(name) == room for name in ("MOBSTER_NATIVE_LIVE_HLS_ROOM_ID","MOBSTER_NATIVE_CAMERA_ROOM_ID"))
    try:
        origin(env.get("MOBSTER_LIVE_CONTROL_ORIGIN", ""))
        checks["https_control_origin"] = True
    except (ValueError, TypeError):
        checks["https_control_origin"] = False
    values = [env.get(name, "") for name in SECRET_NAMES]
    checks["distinct_valid_secrets"] = len(set(values)) == len(values) and all(
        32 <= len(v) <= 128 and all(ch.isascii() and (ch.isalnum() or ch in "-_") for ch in v)
        for v in values)
    checks["automatic_migration_disabled"] = env.get("MOBSTER_APPLY_MIGRATIONS","false").strip().lower() != "true"
    checks["retention_cleanup_disabled"] = env.get("MOBSTER_ENABLE_LIVE_CHAT_CLEANUP","false").strip().lower() != "true"
    return checks

def schema_check(connection):
    # Caller supplies a dedicated authorized test database. Enforce read-only
    # before any inspection, and bound query execution.
    with connection.cursor() as cur:
        cur.execute("SET TRANSACTION READ ONLY")
        cur.execute("SET LOCAL statement_timeout = '5s'")
    status = migration_status(connection)
    return {"ready": bool(status["ready"] and status["appliedVersion"] >= 39),
            "appliedVersion": status["appliedVersion"], "expectedVersion": status["expectedVersion"],
            "pending": status["pending"], "unknown": status["unknown"],
            "unchecked": status["unchecked"], "checksumMismatch": status["checksumMismatch"]}

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check-test-db",action="store_true",
        help="Inspect only the explicitly configured nonproduction MOBSTER_LIVE_REHEARSAL_DATABASE_URL")
    args=parser.parse_args()
    checks=configuration(os.environ)
    result={"configuration":checks,"configurationReady":all(checks.values()),
            "schema":{"ready":False,"status":"not_checked"},
            "mediaRehearsalVerified":False,"androidVerified":False,"productionReady":False}
    if args.check_test_db:
        dsn=os.environ.get("MOBSTER_LIVE_REHEARSAL_DATABASE_URL","")
        if (os.environ.get("MOBSTER_LIVE_REHEARSAL_NONPRODUCTION")!="true" or not dsn
                or dsn==os.environ.get("DATABASE_URL")):
            result["schema"]["status"]="explicit separate test database required"
        else:
            try:
                import psycopg
                with psycopg.connect(dsn,connect_timeout=5) as connection:
                    result["schema"]=schema_check(connection)
            except Exception:
                # DB errors can contain connection details; never print them.
                result["schema"]["status"]="inspection_failed"
    print(json.dumps(result,indent=2,sort_keys=True))
    return 0 if result["configurationReady"] and result["schema"]["ready"] else 1

if __name__=="__main__":
    raise SystemExit(main())
