"""Read-only release switches. Never a substitute for operational proof gates."""
from __future__ import annotations

FEATURES = frozenset(("stories", "dm", "private_enrollment", "live", "consumer_authenticator_enrollment"))

# Insist the actual login, and any effective role, cannot modify the operator
# table. SET ROLE from a privileged login is not a separate runtime identity.
# Column-level grants count too. CREATE ROLE/superuser and owner membership
# can otherwise allow the service to regain mutation rights.
_SQL = """
WITH target AS (
  SELECT c.oid,c.relowner
    FROM pg_catalog.pg_class c
    WHERE c.oid=pg_catalog.to_regclass('mobster_feature_activation')
      AND c.relkind='r' AND c.relpersistence='p'
), roles AS (
  SELECT oid,rolsuper,rolcreaterole,rolbypassrls
    FROM pg_catalog.pg_roles
    WHERE rolname IN (current_user,session_user)
       OR pg_catalog.pg_has_role(current_user,oid,'MEMBER')
       OR pg_catalog.pg_has_role(session_user,oid,'MEMBER')
)
SELECT feature,enabled
  FROM mobster_feature_activation
 WHERE EXISTS (
   SELECT 1 FROM target
   WHERE NOT EXISTS (
     SELECT 1 FROM roles
     WHERE rolsuper OR rolcreaterole OR rolbypassrls
        OR pg_catalog.pg_has_role(roles.oid,target.relowner,'MEMBER')
        OR pg_catalog.has_table_privilege(roles.oid,target.oid,'INSERT,UPDATE,DELETE,TRUNCATE,TRIGGER,REFERENCES')
        OR pg_catalog.has_any_column_privilege(roles.oid,target.oid,'INSERT,UPDATE,REFERENCES')
   )
 )
"""


def activation_snapshot(cursor):
    """Return all known switches; any unavailable/unsafe lookup yields all off.

    A nested psycopg transaction creates a savepoint when the caller already
    owns a transaction. An absent relation or denied SELECT therefore cannot
    leave that caller's transaction aborted. No long-lived cache: disabling a
    feature is effective on the next admitted request. Never write from here.
    """
    disabled = dict.fromkeys(FEATURES, False)
    try:
        with cursor.connection.transaction():
            cursor.execute(_SQL)
            rows = cursor.fetchall()
        if {feature for feature, _ in rows} != FEATURES or len(rows) != len(FEATURES):
            return disabled
        return {feature: enabled is True for feature, enabled in rows}
    except Exception:
        return disabled


def active(cursor, feature):
    """Unknown switches, unavailable DB and unsafe credentials fail closed."""
    return feature in FEATURES and activation_snapshot(cursor).get(feature, False)
