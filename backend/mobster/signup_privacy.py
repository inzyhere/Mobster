"""Atomic account audience selection during new account creation.

No guest or existing credential registration can write another account's mode.
Keep enrollment off unless backend policy, runtime RLS and verified media
delivery are ready; choosing private may never silently fall back to public.
"""
from .ephemeral_api import enabled


def private_signup_available(cursor):
    if not all(enabled(name) for name in (
            "ACCOUNT_PRIVACY", "FOLLOW_APPROVAL", "PRIVATE_DELIVERY_VERIFIED")):
        return False
    from .private_media_gateway import available
    if not available():
        return False
    from .feature_activation import active
    if not active(cursor,"private_enrollment"):
        return False
    from .runtime_preflight import inspect_runtime
    return inspect_runtime(cursor)["ready"]


def validate_signup_mode(cursor, mode):
    from .auth_service import InvalidAuthInput
    if type(mode) is not str or mode not in ("public", "private"):
        raise InvalidAuthInput("Choose public or private")
    if mode == "private" and not private_signup_available(cursor):
        raise InvalidAuthInput("Private account creation is not available yet")
    return mode


def write_signup_privacy(cursor, account_id, mode):
    # Called only inside the transaction that inserts a brand-new account.
    # Public defaults to the existing schema and needs no privacy row.
    if validate_signup_mode(cursor, mode) == "private":
        cursor.execute("""INSERT INTO mobster_account_privacy
            (account_id,account_mode,allow_message_requests,privacy_revision)
            VALUES(%s,'private',true,1)""", (account_id,))
