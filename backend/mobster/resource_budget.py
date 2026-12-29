"""Monthly reservations. Never reset on process restart or assume unlimited capacity."""
import os
from .ephemeral_api import check

def limit(resource):
    amount=os.getenv("MOBSTER_"+resource.upper()+"_MONTHLY_BYTES","0")
    return int(amount) if amount.isdecimal() and len(amount)<19 else 0

def charge(c,resource,size,operation=None):
    ceiling=limit(resource)
    check(0<size<=ceiling,429,"budget_exhausted")
    if operation:
        c.execute("""INSERT INTO mobster_resource_reservation(resource,operation_id,bytes)
            VALUES(%s,%s,%s) ON CONFLICT DO NOTHING""",(resource,operation,size))
        if not c.rowcount:
            return
    c.execute("""INSERT INTO mobster_resource_budget VALUES (%s,date_trunc('month',now() AT TIME ZONE 'UTC')::date,%s)
       ON CONFLICT(resource,period) DO UPDATE SET used_bytes=mobster_resource_budget.used_bytes+excluded.used_bytes
       WHERE mobster_resource_budget.used_bytes<=%s-excluded.used_bytes""",(resource,size,ceiling))
    check(c.rowcount,429,"budget_exhausted")
