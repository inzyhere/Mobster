"""Bounded aggregate operational diagnostics; never expose a query or user ID.

Each probe has a savepoint and short timeout; missing sources or slow queries
return unknown, never a fake zero. No external requests or background polling.
"""
import datetime as dt
from .resource_budget import limit

# Use existing ready/expiry indexes or the scoped pending index.
# Oldest means age of bounded sample, not the full queue.
QUEUES={
    'uploadReady':"""SELECT created_at AS stamp FROM fluxhub_upload_outbox
         WHERE state IN ('pending','failed') AND available_at<=statement_timestamp()
         ORDER BY available_at,created_at LIMIT 1001""",
    'uploadExpiredLease':"""SELECT lease_until AS stamp FROM fluxhub_upload_outbox
         WHERE state='processing' AND lease_until<=statement_timestamp()
         ORDER BY lease_until LIMIT 1001""",
    'publicationPending':"""SELECT admitted_at AS stamp FROM mobster_publication_notice_job
         WHERE completed_at IS NULL ORDER BY admitted_at,content_id LIMIT 1001""",
    'pushReady':"""SELECT available_at AS stamp FROM mobster_push_outbox
         WHERE outcome IS NULL AND available_at<=statement_timestamp() AND expires_at>statement_timestamp()
           AND (lease_until IS NULL OR lease_until<=statement_timestamp()) AND attempts<5
         ORDER BY available_at,notification_id,binding_id LIMIT 1001""",
    'moderationNoticesPending':"""SELECT created_at AS stamp FROM mobster_moderation_notice_outbox
         WHERE state='pending' ORDER BY created_at,notice_id LIMIT 1001""",
    'searchWatchDue':"""SELECT due AS stamp FROM mobster_video_watch_job
         WHERE due<=statement_timestamp() AND (lease_until IS NULL OR lease_until<=statement_timestamp())
         ORDER BY due,origin LIMIT 1001""",
    'recentRateBuckets':"""SELECT updated_at AS stamp FROM api_rate_limit_bucket
         WHERE updated_at>=statement_timestamp()-interval '5 minutes'
         ORDER BY updated_at LIMIT 1001""",
}
# Application reservations, NOT provider billing limits. Origin operation
# resource has a historical bytes env suffix but is a count.
RESOURCES={
    'story_ingress':'bytes','story_provider_read':'bytes','story_egress':'bytes',
    'private_provider_read':'bytes','private_egress':'bytes','private_origin_operations':'operations',
    'operator_review_provider_read':'bytes','operator_review_egress':'bytes','operator_review_origin_operations':'operations',
}


def _probe(db,sql,args=()):
    with db.transaction(),db.cursor() as cur:
        cur.execute("SELECT current_setting('statement_timeout')")
        original=cur.fetchone()[0]
        cur.execute("SET LOCAL statement_timeout='250ms'")
        cur.execute(sql,args)
        rows=cur.fetchall()
        cur.execute("SELECT set_config('statement_timeout',%s,true)",(original,))
    return rows


def queue_sample(db,query):
    try:
        rows=_probe(db,"SELECT count(*),GREATEST(0,extract(epoch FROM clock_timestamp()-min(stamp))::bigint) FROM ("+query+") AS bounded")
        count,age=rows[0]
        if type(count) is not int or not 0<=count<=1001:raise ValueError('invalid queue sample')
        return {'status':'observed','count':min(1000,count),'atLeast':count>1000,
                'oldestSampleSeconds':max(0,int(age)) if count else None}
    except Exception:
        return {'status':'unknown','count':None,'atLeast':False,'oldestSampleSeconds':None}


def budget_sample(db,period=None):
    if period is None:period=dt.datetime.now(dt.timezone.utc).date().replace(day=1)
    try:
        rows=_probe(db,"""SELECT resource,used_bytes FROM mobster_resource_budget
          WHERE resource=ANY(%s) AND period=%s LIMIT 9""",(list(RESOURCES),period))
        reservations=dict(rows)
        if len(rows)!=len(reservations) or any(k not in RESOURCES or type(v)is not int or v<0 for k,v in rows):
            raise ValueError('invalid reservation sample')
    except Exception:
        reservations=None
    out={}
    for resource,unit in RESOURCES.items():
        cap=limit(resource)
        used=None if reservations is None else reservations.get(resource,0)
        out[resource]={'unit':unit,'status':'unknown' if used is None else 'observed',
          'configuredLimit':cap,'reserved':used,
          'remaining':None if used is None else max(0,cap-used),
          'enabled':cap>0}
    return out


def database_cache_sample(db):
    # PostgreSQL buffer hits, not Android/HTTP cache hits nor provider usage.
    try:
        rows=_probe(db,"""SELECT blks_read,blks_hit,numbackends,stats_reset
          FROM pg_catalog.pg_stat_database WHERE datname=current_database()""")
        read,hit,sessions,reset=rows[0]
        if any(type(x)is not int or x<0 for x in (read,hit,sessions)) or reset is None:
            raise ValueError('no database stats')
        total=read+hit
        return {'status':'observed','readBlocks':read,'hitBlocks':hit,'connections':sessions,
                'hitBasisPoints':(hit*10000//total) if total else None,
                'statsResetAt':reset.astimezone(dt.timezone.utc).isoformat()}
    except Exception:
        return {'status':'unknown','readBlocks':None,'hitBlocks':None,'connections':None,
                'hitBasisPoints':None,'statsResetAt':None}


def snapshot(db):
    with db.cursor() as cur:
        cur.execute("SELECT clock_timestamp()")
        now=cur.fetchone()[0].astimezone(dt.timezone.utc)
    return {'scope':'bounded_operations_aggregate','observedAt':now.isoformat(),
        'budgetPeriod':now.date().replace(day=1).isoformat(),
        'queues':{k:queue_sample(db,q) for k,q in QUEUES.items()},
        'appReservations':budget_sample(db,now.date().replace(day=1)),'databaseBufferCache':database_cache_sample(db),
        'providerQuota':{'status':'unknown'}}
