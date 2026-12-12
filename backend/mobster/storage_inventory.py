"""Read-only operator inventory and provider-neutral logical capacity accounting.

No deletion, replication, public endpoint or client-supplied provider URLs.
Bucket pages are not a transactional snapshot; unmatched objects are candidates
for investigation, never proof that deletion is safe.
"""
from __future__ import annotations
from .storage_lifecycle import quota_limits


def capacity_report(connection):
    owner_limit,total_limit = quota_limits()
    with connection.cursor() as cur:
        cur.execute("""SELECT storage_provider,count(*),COALESCE(sum(expected_size_bytes),0)
            FROM fluxhub_upload_session WHERE staging_cleaned_at IS NULL
            GROUP BY storage_provider ORDER BY storage_provider""")
        reservations = cur.fetchall()
        cur.execute("""SELECT provider_key,count(*),COALESCE(sum(size_bytes),0)
            FROM fluxhub_content_storage_location WHERE state <> 'deleted'
            GROUP BY provider_key ORDER BY provider_key""")
        locations = cur.fetchall()
    # The same origin may appear in both ledgers. Do not sum them together.
    providers = {}
    for key,count,size in reservations:
        providers.setdefault(key,{}).update(reservedUploads=int(count),reservedBytes=int(size))
    for key,count,size in locations:
        providers.setdefault(key,{}).update(registeredLocations=int(count),registeredBytes=int(size))
    total = sum(int(r[2]) for r in reservations)
    return {"accountLimitBytes":owner_limit,"platformLimitBytes":total_limit,
            "reservedBytes":total,"reservationHeadroomBytes":max(0,total_limit-total),
            "providers":[{"provider":key,"reservedUploads":0,"reservedBytes":0,
                          "registeredLocations":0,"registeredBytes":0,**values}
                         for key,values in sorted(providers.items())]}


def reconcile_page(connection, storage, *, limit=100, cursor=None):
    provider = getattr(storage,"PROVIDER",None)
    if not isinstance(provider,str) or not callable(getattr(storage,"inventory_page",None)):
        raise ValueError("configured inventory-capable provider required")
    if type(limit) is not int or not 1 <= limit <= 500:
        raise ValueError("inventory limit must be 1 to 500")
    page = storage.inventory_page(limit=limit,cursor=cursor)
    items = page["items"]
    if not isinstance(items,list) or len(items) > limit:
        raise ValueError("invalid inventory page")
    observed = {}
    for row in items:
        key,size = row["key"],row["sizeBytes"]
        if not isinstance(key,str) or not 1 <= len(key) <= 2048 or key in observed:
            raise ValueError("invalid or duplicate inventory reference")
        if type(size) is not int or size < 0:
            raise ValueError("invalid observed size")
        observed[key] = size
    expected = {}
    if observed:
        with connection.cursor() as cur:
            cur.execute("""SELECT storage_object_key,expected_size_bytes
                FROM fluxhub_upload_session
                WHERE storage_provider = %s AND staging_cleaned_at IS NULL
                  AND storage_object_key = ANY(%s)""",(provider,list(observed)))
            for key,size in cur.fetchall():
                expected.setdefault(key,set()).add(int(size))
            cur.execute("""SELECT provider_object_ref,size_bytes
                FROM fluxhub_content_storage_location
                WHERE provider_key = %s AND state <> 'deleted'
                  AND provider_object_ref = ANY(%s)""",(provider,list(observed)))
            for key,size in cur.fetchall():
                expected.setdefault(key,set()).add(int(size))
    counts = {"matched":0,"sizeMismatch":0,"unreferenced":0}
    sizes = dict.fromkeys(counts,0)
    findings = []
    for key,size in observed.items():
        known = expected.get(key)
        status = "unreferenced" if not known else "matched" if known == {size} else "sizeMismatch"
        counts[status] += 1
        sizes[status] += size
        if status != "matched":
            findings.append({"objectRef":key,"status":status,"observedBytes":size,
                             "expectedBytes":sorted(known or ())})
    return {"provider":provider,"pageObjects":len(observed),"pageBytes":sum(observed.values()),
            "counts":counts,"bytesByStatus":sizes,"findings":findings,
            "nextCursor":page.get("nextCursor"),
            "scope":"current-object page only; unmatched does not authorize deletion"}


def main():
    import argparse
    import json
    import os
    import psycopg
    from .neon_object_storage import NeonObjectStorage
    parser = argparse.ArgumentParser(description="Read-only Mobster storage reconciliation")
    parser.add_argument("--capacity",action="store_true")
    parser.add_argument("--limit",type=int,default=100)
    parser.add_argument("--cursor")
    args = parser.parse_args()
    with psycopg.connect(os.environ["DATABASE_URL"],connect_timeout=10) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        if args.capacity:
            result = capacity_report(connection)
        else:
            storage = NeonObjectStorage.from_environment()
            result = reconcile_page(connection,storage,limit=args.limit,cursor=args.cursor)
        print(json.dumps(result,indent=2))


if __name__ == "__main__":
    main()
