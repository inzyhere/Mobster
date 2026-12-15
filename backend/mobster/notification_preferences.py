"""Compatibility response for older clients. Android controls system alerts."""
from .notification_service import _id

DEFAULTS={key:True for key in ("likes","comments","replies","followers","pushEnabled","commentLikes")}
FIELDS={key:key for key in DEFAULTS}

def preferences(connection, account_id):
    _id(account_id)
    return dict(DEFAULTS)

def change_preferences(connection, account_id, payload):
    _id(account_id)
    if not isinstance(payload,dict) or not payload or set(payload)-FIELDS.keys():
        raise ValueError("invalid notification preferences")
    if any(type(value) is not bool for value in payload.values()):
        raise ValueError("preferences require boolean values")
    # Old clients cannot disable account-wide activity or other devices.
    return dict(DEFAULTS)
