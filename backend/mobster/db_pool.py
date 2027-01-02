"""Opt-in, process-local reuse for the existing synchronous PostgreSQL factory.

Use the official psycopg pool; preserve both explicit close() and transaction
context-manager call sites. Never pool migrations or the realtime LISTEN socket.
"""
from __future__ import annotations

import atexit
import logging
import os
from threading import Lock

logger = logging.getLogger(__name__)


class DatabasePoolUnavailable(RuntimeError):
    """A bounded pool could not provide a checkout; never bypass the limit."""


def validate_direct_pool_hosts(hosts):
    """Reject known transaction pooler endpoints for session-reset pooling."""
    if not isinstance(hosts, str) or not hosts.strip():
        raise ValueError("application database pool requires an explicit direct host")
    for host in hosts.split(","):
        host = host.strip().lower().rstrip(".")
        if not host or any(label.endswith("-pooler") for label in host.split(".")):
            raise ValueError("application database pool requires direct PostgreSQL, not a transaction pooler")


def require_direct_pool_dsn(dsn):
    # Use libpq's parser for both PostgreSQL URLs and keyword conninfo.
    # Error messages must not disclose the connection string or credentials.
    from psycopg.conninfo import conninfo_to_dict
    try:
        options = conninfo_to_dict(dsn)
    except Exception:
        raise ValueError("invalid application database pool connection configuration") from None
    if options.get("service") or options.get("hostaddr"):
        raise ValueError("application database pool requires an explicit direct hostname")
    validate_direct_pool_hosts(options.get("host"))


class ConnectionLease:
    """A single checkout; close is idempotent and invalidates the lease."""

    __slots__ = ("_pool", "_connection")

    def __init__(self, pool, connection):
        self._pool = pool
        self._connection = connection

    @property
    def closed(self):
        return self._connection is None or self._connection.closed

    def __getattr__(self, name):
        connection = self._connection
        if connection is None:
            raise RuntimeError("database connection lease is closed")
        return getattr(connection, name)

    def __enter__(self):
        if self.closed:
            raise RuntimeError("database connection lease is closed")
        return self

    def __exit__(self, exc_type, exc, traceback):
        try:
            if not self.closed:
                if exc_type is None:
                    self.commit()
                else:
                    try:
                        self.rollback()
                    except Exception:
                        logger.warning("Database rollback failed; returning connection for pool cleanup")
        finally:
            self.close()
        return False

    def close(self):
        connection = self._connection
        if connection is None:
            return
        # Invalidate before returning; a repeated close must not return a
        # connection now owned by another request.
        self._connection = None
        self._pool.putconn(connection)


def reset_connection(connection):
    """Pool calls this after rollback, before making the connection available."""
    # PostgreSQL session state (including role, temp objects, advisory locks,
    # and GUCs) must not survive between independent request leases.
    connection.autocommit = True
    try:
        with connection.cursor() as cursor:
            cursor.execute("DISCARD ALL", prepare=False)
    finally:
        connection.autocommit = False


class DatabaseConnector:
    """Lazily start at most one pool in each server worker process."""

    def __init__(self, dsn, direct_connect, *, enabled=False, max_size=6,
                 pool_factory=None):
        if type(max_size) is not int or not 2 <= max_size <= 16:
            raise ValueError("database pool size must be between 2 and 16")
        self._dsn = dsn
        self._direct_connect = direct_connect
        self._enabled = enabled
        self._max_size = max_size
        self._pool_factory = pool_factory
        self._pool = None
        self._pid = None
        self._lock = Lock()

    def __call__(self):
        from .privacy_tracing import trace_stage
        with trace_stage("db.checkout"):
            return self._checkout()

    def _checkout(self):
        if not self._enabled:
            return self._direct_connect(self._dsn, connect_timeout=10)
        pid = os.getpid()
        if self._pid is not None and self._pid != pid:
            raise RuntimeError("database pool must not be opened before worker fork")
        with self._lock:
            if self._pool is None:
                factory = self._pool_factory
                if factory is None:
                    require_direct_pool_dsn(self._dsn)
                    from psycopg_pool import ConnectionPool
                    factory = ConnectionPool
                pool = factory(
                    conninfo=self._dsn,
                    kwargs={"connect_timeout": 10, "prepare_threshold": None},
                    min_size=0, max_size=self._max_size,
                    timeout=12, max_waiting=16,
                    max_idle=60, max_lifetime=600,
                    reconnect_timeout=15, num_workers=2,
                    check=factory.check_connection,
                    reset=reset_connection, open=False,
                    name="mobster-db",
                )
                self._pid = pid
                pool.open(wait=False)
                self._pool = pool
                atexit.register(self.close)
            pool = self._pool
        # Never hold the initialization lock during a potentially queued checkout.
        try:
            connection = pool.getconn()
        except Exception as exc:
            raise DatabasePoolUnavailable("database checkout unavailable") from exc
        return ConnectionLease(pool, connection)

    def close(self):
        if self._pid is not None and self._pid != os.getpid():
            return
        with self._lock:
            if self._pool is not None:
                # A closed connector is intentionally not reopened during shutdown.
                self._pool.close()
