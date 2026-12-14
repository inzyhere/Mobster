"""Explicit creator recommendation preferences, isolated by authenticated account."""
from __future__ import annotations

import uuid

MAX_KEYS = 1000
MAX_BATCH = 100


def normalize_key(value):
    if not isinstance(value, str):
        raise ValueError("invalid creator key")
    platform, separator, creator = value.partition(":")
    platform, creator = platform.strip().lower(), creator.strip().lower()
    if (not separator or not platform or not creator or len(platform) > 80
            or len(creator) > 200 or any(ord(c) < 32 or ord(c) == 127 for c in value)):
        raise ValueError("invalid creator key")
    key = platform + ":" + creator
    try:
        key.encode("utf-8")
    except UnicodeError as exc:
        raise ValueError("invalid creator key") from exc
    return key


def decode_keys(payload):
    if not isinstance(payload, dict) or set(payload) != {"keys"}:
        raise ValueError("creator keys required")
    keys = payload["keys"]
    if not isinstance(keys, list) or not 1 <= len(keys) <= MAX_BATCH:
        raise ValueError("invalid creator batch")
    return sorted({normalize_key(key) for key in keys})


def _owner(account_id):
    return str(uuid.UUID(str(account_id)))


def _keys(cursor, owner):
    cursor.execute("""SELECT creator_key FROM mobster_creator_suppression
                      WHERE account_id = %s ORDER BY creator_key""", (owner,))
    return [row[0] for row in cursor.fetchall()]


def get_suppressions(connection, account_id):
    with connection.cursor() as cursor:
        return {"keys": _keys(cursor, _owner(account_id))}


def add_suppressions(connection, account_id, payload):
    owner = _owner(account_id)
    incoming = decode_keys(payload)
    with connection.cursor() as cursor:
        # Serialize per-account additions, including the capacity check.
        cursor.execute("SELECT account_id FROM fluxhub_account WHERE account_id = %s FOR UPDATE", (owner,))
        if cursor.fetchone() is None:
            raise PermissionError("sign-in is required")
        existing = set(_keys(cursor, owner))
        additions = set(incoming) - existing
        if len(existing) + len(additions) > MAX_KEYS:
            raise ValueError("creator suppression capacity reached")
        for key in sorted(additions):
            cursor.execute("""INSERT INTO mobster_creator_suppression (account_id, creator_key)
                              VALUES (%s, %s) ON CONFLICT DO NOTHING""", (owner, key))
        return {"keys": sorted(existing | additions)}


def remove_suppressions(connection, account_id, payload):
    owner = _owner(account_id)
    if not isinstance(payload, dict) or set(payload) != {"action", "keys"} or payload["action"] != "remove":
        raise ValueError("invalid creator removal")
    incoming = decode_keys({"keys": payload["keys"]})
    with connection.cursor() as cursor:
        cursor.execute("SELECT account_id FROM fluxhub_account WHERE account_id = %s FOR UPDATE", (owner,))
        if cursor.fetchone() is None:
            raise PermissionError("sign-in is required")
        for key in incoming:
            cursor.execute("""DELETE FROM mobster_creator_suppression
                              WHERE account_id = %s AND creator_key = %s""", (owner, key))
        return {"keys": _keys(cursor, owner)}


def change_suppressions(connection, account_id, payload):
    if isinstance(payload, dict) and payload.get("action") == "remove":
        return remove_suppressions(connection, account_id, payload)
    return add_suppressions(connection, account_id, payload)
