"""Account notification preferences; no device registration or push sends."""
from .notification_service import _id

FIELDS={"likes":"likes","comments":"comments","replies":"replies",
        "followers":"followers","pushEnabled":"push_enabled","commentLikes":"comment_likes"}
DEFAULTS={"likes":True,"comments":True,"replies":True,"followers":True,
          "pushEnabled":False,"commentLikes":True}


def preferences(connection, account_id):
    owner=_id(account_id)
    with connection.cursor() as cur:
        cur.execute("""SELECT likes,comments,replies,followers,push_enabled,comment_likes
            FROM mobster_notification_preference WHERE account_id=%s""",(owner,))
        row=cur.fetchone()
    return dict(zip(FIELDS,map(bool,row))) if row is not None else dict(DEFAULTS)


def change_preferences(connection, account_id, payload):
    owner=_id(account_id)
    if not isinstance(payload,dict) or not payload or set(payload)-FIELDS.keys():
        raise ValueError("invalid notification preferences")
    if any(type(value) is not bool for value in payload.values()):
        raise ValueError("preferences require boolean values")
    keys=sorted(payload)
    columns=[FIELDS[key] for key in keys]
    # Only fixed allowlisted column names are interpolated. Partial writes
    # preserve unrelated preferences changed on another device.
    with connection.cursor() as cur:
        cur.execute("INSERT INTO mobster_notification_preference(account_id,"+
                    ",".join(columns)+") VALUES ("+",".join(["%s"]*(len(keys)+1))+
                    ") ON CONFLICT(account_id) DO UPDATE SET "+
                    ",".join(col+"=EXCLUDED."+col for col in columns),
                    (owner,*(payload[key] for key in keys)))
    return preferences(connection,owner)
