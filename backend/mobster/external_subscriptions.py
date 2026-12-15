"""Private native-account external subscriptions. No provider mutations."""
from .external_creator_identity import validate_key
from .notification_service import _id

PAGE=100

def list_subscriptions(db,account,after=None):
    owner=_id(account)
    if after is not None:
        after=validate_key(after)
    with db.cursor() as cur:
        cur.execute("""SELECT creator_key,display_name FROM mobster_external_subscription
            WHERE account_id=%s AND (%s::text IS NULL OR creator_key>%s)
            ORDER BY creator_key LIMIT %s""",(owner,after,after,PAGE+1))
        rows=cur.fetchall()
    return {"items":[{"key":r[0],"name":r[1]} for r in rows[:PAGE]],
            "nextCursor":rows[PAGE-1][0] if len(rows)>PAGE else None}

def subscription_keys(db,account):
    with db.cursor() as cur:
        cur.execute("SELECT creator_key FROM mobster_external_subscription WHERE account_id=%s",(_id(account),))
        return [r[0] for r in cur.fetchall()]

def change_subscription(db,account,payload):
    owner=_id(account)
    if not isinstance(payload,dict) or set(payload)!={"key","name","following"} or type(payload["following"]) is not bool:
        raise ValueError("invalid subscription")
    key=validate_key(payload["key"])
    name=payload["name"]
    if not isinstance(name,str) or len(name)>100 or any(ord(c)<32 or ord(c)==127 for c in name):
        raise ValueError("invalid creator name")
    name=name.strip() or key.partition(":")[2][:100]
    with db.cursor() as cur:
        if payload["following"]:
            cur.execute("""INSERT INTO mobster_external_subscription(account_id,creator_key,display_name)
                VALUES (%s,%s,%s) ON CONFLICT(account_id,creator_key) DO NOTHING""",(owner,key,name))
        else:
            cur.execute("DELETE FROM mobster_external_subscription WHERE account_id=%s AND creator_key=%s",(owner,key))
    return {"key":key,"name":name,"following":payload["following"]}
