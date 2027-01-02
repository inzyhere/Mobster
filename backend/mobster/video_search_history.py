"""Account-scoped submitted history, default on for new accounts. GET never records queries."""
import hashlib
import json
import unicodedata

MAX_HISTORY=30
MAX_BODY=4096


def parse_action(raw):
    if not isinstance(raw,bytes) or len(raw)>MAX_BODY:
        raise ValueError("invalid body")
    value=json.loads(raw)
    if not isinstance(value,dict):
        raise ValueError("invalid action")
    action=value.get("action")
    if action in ("enable","disable","clear"):
        if set(value)!={"action"}:
            raise ValueError("unexpected fields")
        return action,None
    if action not in ("record","remove") or set(value)!={"action","query"}:
        raise ValueError("invalid action")
    q=value["query"]
    if not isinstance(q,str) or not 1<=len(q)<=512 or any(ord(c)<32 or ord(c)==127 for c in q):
        raise ValueError("invalid query")
    q=unicodedata.normalize("NFKC"," ".join(q.split()))
    if not 1<=len(q)<=512:
        raise ValueError("invalid query")
    return action,q


def read_history(connection,account_id):
    with connection.cursor() as cur:
        cur.execute("""SELECT s.enabled, h.query_text
            FROM mobster_video_search_history_settings s
            LEFT JOIN LATERAL (
                SELECT query_text,searched_at,query_key
                FROM mobster_video_search_history
                WHERE account_id=s.account_id AND s.enabled
                  AND searched_at>=now()-interval '90 days'
                ORDER BY searched_at DESC,query_key LIMIT 30
            ) h ON TRUE
            WHERE s.account_id=%s
            ORDER BY h.searched_at DESC NULLS LAST,h.query_key""",(account_id,))
        rows=cur.fetchall()
    # No settings row means no explicit prior preference. Keep existing disable
    # decisions respected rather than silently restoring previously deleted history.
    enabled=bool(rows[0][0]) if rows else True
    return {"enabled":enabled,"queries":[q for _,q in rows if q is not None] if enabled else []}


def change_history(connection,account_id,action,query=None):
    # Serialize opt-in, disable, clear and record across all API workers.
    with connection.cursor() as cur:
        cur.execute("""INSERT INTO mobster_video_search_history_settings(account_id,enabled)
            VALUES (%s,TRUE) ON CONFLICT DO NOTHING""",(account_id,))
        cur.execute("""SELECT enabled FROM mobster_video_search_history_settings
            WHERE account_id=%s FOR UPDATE""",(account_id,))
        enabled=cur.fetchone()[0]
        if action in ("enable","disable"):
            enabled=action=="enable"
            cur.execute("""UPDATE mobster_video_search_history_settings SET enabled=%s
                WHERE account_id=%s""",(enabled,account_id))
        if action in ("clear","disable"):
            cur.execute("DELETE FROM mobster_video_search_history WHERE account_id=%s",(account_id,))
        if action=="remove":
            key=hashlib.sha256(query.casefold().encode()).hexdigest()
            cur.execute("DELETE FROM mobster_video_search_history WHERE account_id=%s AND query_key=%s",(account_id,key))
        if action=="record" and enabled:
            key=hashlib.sha256(query.casefold().encode()).hexdigest()
            cur.execute("""INSERT INTO mobster_video_search_history(account_id,query_key,query_text)
                VALUES (%s,%s,%s)
                ON CONFLICT(account_id,query_key) DO UPDATE SET
                    query_text=excluded.query_text,searched_at=now()""",(account_id,key,query))
            cur.execute("""DELETE FROM mobster_video_search_history WHERE account_id=%s
                AND (searched_at<now()-interval '90 days' OR query_key NOT IN (
                    SELECT query_key FROM mobster_video_search_history WHERE account_id=%s
                    ORDER BY searched_at DESC,query_key LIMIT 30))""",(account_id,account_id))
    return read_history(connection,account_id)
