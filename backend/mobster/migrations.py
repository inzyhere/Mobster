"""Ordered PostgreSQL SQL migration runner.

Run from a trusted backend deployment/administration process, never from Android.
Migration files are immutable once applied. Each file is executed atomically and
tracked by its numeric filename prefix.
"""
from pathlib import Path
import hashlib
import re


_VERSIONED_SQL = re.compile(r"^(\d{3,})_[a-z0-9_]+\.sql$")


class MigrationError(RuntimeError):
    pass


def _migration_files(migration_dir):
    root = Path(migration_dir)
    if not root.is_dir():
        raise MigrationError("migration directory does not exist")
    files = []
    versions = set()
    for path in root.iterdir():
        if path.suffix != ".sql":
            continue
        match = _VERSIONED_SQL.fullmatch(path.name)
        if not match:
            raise MigrationError("invalid migration filename: " + path.name)
        version = int(match.group(1))
        if version in versions:
            raise MigrationError("duplicate migration version: " + str(version))
        versions.add(version)
        files.append((version, path))
    return sorted(files, key=lambda item: item[0])


def _without_transaction_wrapper(sql):
    lines = sql.splitlines()
    for index, line in enumerate(lines):
        if line.strip().upper() == "BEGIN;":
            del lines[index]
            break
    for index in range(len(lines) - 1, -1, -1):
        if lines[index].strip().upper() == "COMMIT;":
            del lines[index]
            break
    return "\n".join(lines).strip()

def _migration_sql_and_checksums(path):
    raw = path.read_bytes()
    sql = _without_transaction_wrapper(raw.decode("utf-8"))
    if not sql:
        raise MigrationError("empty migration: " + path.name)
    canonical = hashlib.sha256(sql.encode("utf-8")).hexdigest()
    accepted = {canonical}
    # Production migration 014 was recorded by the legacy runner using the
    # complete file bytes (including BEGIN/COMMIT and the trailing newline).
    # Accept only that exact, independently verified historical file digest.
    legacy = "75f166c28f7d968dabcd25e1099888e69d4c3dbbe3a3cbb50a15d17ea112060e"
    if (path.name == "014_upload_scan_ready_index.sql"
            and hashlib.sha256(raw).hexdigest() == legacy):
        accepted.add(legacy)
    return sql, canonical, accepted


def apply_migrations(connection, migration_dir=None):
    """Apply unapplied migrations; caller supplies a dedicated PostgreSQL connection."""
    if connection is None:
        raise ValueError("connection is required")
    if migration_dir is None:
        migration_dir = Path(__file__).resolve().parents[1] / "migrations"
    files = _migration_files(migration_dir)
    lock_key = "fluxhub:postgres:migrations"
    locked = False
    applied = []

    try:
        with connection.cursor() as cur:
            cur.execute("SELECT pg_advisory_lock(hashtext(%s)::bigint)", (lock_key,))
            locked = True
            cur.execute(
                """CREATE TABLE IF NOT EXISTS fluxhub_schema_migration (
                     version INTEGER PRIMARY KEY,
                     checksum CHAR(64),
                     applied_at TIMESTAMPTZ NOT NULL DEFAULT now()
                   )"""
            )
            cur.execute("ALTER TABLE fluxhub_schema_migration ADD COLUMN IF NOT EXISTS checksum CHAR(64)")
        connection.commit()

        for version, path in files:
            with connection.cursor() as cur:
                cur.execute(
                    "SELECT checksum FROM fluxhub_schema_migration WHERE version = %s",
                    (version,),
                )
                existing = cur.fetchone()
                sql, checksum, accepted_checksums = _migration_sql_and_checksums(path)
                if existing:
                    if not existing[0]:
                        # Legacy baseline migration 001 recorded its version before
                        # checksum support existed. Pin its current reviewed contents.
                        cur.execute(
                            "UPDATE fluxhub_schema_migration SET checksum = %s WHERE version = %s AND checksum IS NULL",
                            (checksum, version),
                        )
                        connection.commit()
                        continue
                    if existing[0].strip() not in accepted_checksums:
                        raise MigrationError("applied migration checksum changed: " + path.name)
                    continue
                cur.execute(sql)
                cur.execute(
                    "INSERT INTO fluxhub_schema_migration(version, checksum) VALUES (%s, %s) ON CONFLICT (version) DO UPDATE SET checksum = COALESCE(fluxhub_schema_migration.checksum, EXCLUDED.checksum)",
                    (version, checksum),
                )
            connection.commit()
            applied.append(version)

        return applied
    except Exception:
        connection.rollback()
        raise
    finally:
        if locked:
            try:
                with connection.cursor() as cur:
                    cur.execute("SELECT pg_advisory_unlock(hashtext(%s)::bigint)", (lock_key,))
                connection.commit()
            except Exception:
                connection.rollback()


def migration_status(connection, migration_dir=None):
    """Read-only comparison against the exact checked-in migration files."""
    if migration_dir is None:
        migration_dir = Path(__file__).resolve().parents[1] / "migrations"
    expected = {}
    for version, path in _migration_files(migration_dir):
        _, _, expected[version] = _migration_sql_and_checksums(path)
    with connection.cursor() as cur:
        cur.execute("SELECT to_regclass('fluxhub_schema_migration')")
        if cur.fetchone()[0] is None:
            applied = {}
        else:
            cur.execute("SELECT version, checksum FROM fluxhub_schema_migration ORDER BY version")
            applied = {int(v): str(c).strip() if c else None for v,c in cur.fetchall()}
    missing = sorted(expected.keys() - applied.keys())
    unknown = sorted(applied.keys() - expected.keys())
    unchecked = sorted(v for v in expected.keys() & applied.keys() if not applied[v])
    mismatches = sorted(v for v in expected.keys() & applied.keys()
                        if applied[v] and applied[v] not in expected[v])
    return {"ready": not (missing or unknown or unchecked or mismatches),
            "expectedVersion": max(expected, default=0),
            "appliedVersion": max(applied, default=0),
            "pending": missing, "unknown": unknown,
            "unchecked": unchecked, "checksumMismatch": mismatches}
