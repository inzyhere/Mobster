"""Commit conservative provider budgets before remote I/O; never refund a timeout."""
import os
from .ephemeral_api import check, uid

RESOURCES=("get","put","cleanup_list","cleanup_delete","read_bytes")
MAX_WRITE_ATTEMPTS=3

def limit(resource):
    value=os.getenv("MOBSTER_STORY_B2_"+resource.upper()+"_DAILY","0")
    return int(value) if value.isascii() and value.isdecimal() and len(value)<19 else 0

def configured():
    return all(limit(resource)>0 for resource in RESOURCES)

def reserve(factory,resource,count=1,write=None):
    check(resource in RESOURCES and type(count) is int and 0<count<=limit(resource),429,"story_provider_budget")
    check(factory is not None,503,"story_provider_budget_unavailable")
    with factory() as db, db.cursor() as c:
        c.execute("""INSERT INTO mobster_story_b2_daily_usage VALUES (%s,
            (clock_timestamp() AT TIME ZONE 'UTC')::date,%s)
            ON CONFLICT(resource,period) DO UPDATE
            SET used=mobster_story_b2_daily_usage.used+excluded.used
            WHERE mobster_story_b2_daily_usage.used<=%s-excluded.used""",(resource,count,limit(resource)))
        check(c.rowcount,429,"story_provider_budget")
        if write is not None:
            upload,part=write
            c.execute("""INSERT INTO mobster_story_b2_write_attempt(upload_id,object_part,attempts)
                VALUES (%s,%s,1) ON CONFLICT(upload_id,object_part) DO UPDATE
                SET attempts=mobster_story_b2_write_attempt.attempts+1,last_attempt_at=clock_timestamp()
                WHERE mobster_story_b2_write_attempt.attempts<%s""",(uid(upload),part,MAX_WRITE_ATTEMPTS))
            check(c.rowcount,429,"story_provider_write_attempts")
        # context commit must succeed before provider dispatch
