"""Bounded, platform-neutral aggregation of the registered public metadata providers.

Each lane preserves its existing signed continuation and independent upstream quota.
No source-page record is a native playback or download grant.
"""
import os
import re
import uuid
import threading
from concurrent.futures import ThreadPoolExecutor, wait
from .provider_gateway import PROVIDERS, discover_provider, ProviderUnavailable
from .feed_continuation import InvalidContinuation
from .provider_deduplication import MAX_CURSOR_LENGTH
from .recommendation.service import rank_provider_candidates

BATCH_PATH = "/feed/providers/batch"
QUOTA_KEY = "mobster.provider_batch.reserve"
_MAX_LANES = 3
_POOL = ThreadPoolExecutor(max_workers=4, thread_name_prefix="mobster-provider-batch")
_SLOTS = threading.BoundedSemaphore(4)
_DEADLINE = 6.5


def enabled():
    return os.environ.get("MOBSTER_PROVIDER_BATCH_ENABLED", "false").strip().lower() == "true"


def primary_enabled():
    # Automatic discovery is separately staged until provider capacity is verified.
    return os.environ.get("MOBSTER_PRIMARY_PROVIDER_FEED_ENABLED", "false").strip().lower() == "true"


def validate(payload):
    if not isinstance(payload, dict) or "lanes" not in payload or set(payload) - {"lanes", "nativeMusic", "primary"}:
        raise ValueError("expected lanes")
    if "primary" in payload and (payload["primary"] is not True or "nativeMusic" in payload):
        raise ValueError("invalid primary provider request")
    raw = payload["lanes"]
    if not isinstance(raw, list) or not 1 <= len(raw) <= _MAX_LANES:
        raise ValueError("one to three lanes required")
    lanes = []
    names = set()
    for row in raw:
        if not isinstance(row, dict) or not {"provider", "surface", "q"} <= set(row) or set(row) - {
            "provider", "surface", "q", "cursor", "session"
        }:
            raise ValueError("invalid provider lane")
        provider, surface, term = row["provider"], row["surface"], row["q"]
        if (not isinstance(provider, str) or provider not in PROVIDERS or
                not isinstance(surface, str) or surface not in PROVIDERS[provider][0]):
            raise ValueError("unsupported provider/surface lane")
        if not isinstance(term, str) or any(ord(c) < 32 for c in term):
            raise ValueError("invalid lane query")
        # Echo the exact validated client query. Adapters normalize internally
        # for cursor scope, avoiding cross-language Unicode casefold mismatches.
        if not 2 <= len(term) <= 100 or not 2 <= len(" ".join(term.split()).casefold()) <= 100:
            raise ValueError("invalid lane query length")
        name = provider + ":" + surface
        if name in names:
            raise ValueError("duplicate provider/surface lane")
        names.add(name)
        cursor, session = row.get("cursor"), row.get("session")
        if (cursor is None) != (session is None):
            raise ValueError("invalid continuation pair")
        if cursor is not None:
            if (not isinstance(cursor, str) or not 1 <= len(cursor) <= MAX_CURSOR_LENGTH or
                    not re.fullmatch(r"[A-Za-z0-9_-]+", cursor) or not isinstance(session, str)):
                raise ValueError("invalid continuation")
            try:
                if str(uuid.UUID(session)) != session:
                    raise ValueError("invalid session")
            except (ValueError, TypeError, AttributeError) as exc:
                raise ValueError("invalid session") from exc
        lanes.append({"key": name, "provider": provider, "surface": surface,
                      "q": term, "cursor": cursor, "session": session})
    return lanes


def _result(lane, status, *, retry_after=None, page=None):
    output = {k: lane[k] for k in ("key", "provider", "surface", "q")}
    output.update(status=status, items=[], hasMore=False, continuation=None)
    if page is not None:
        output["items"] = page["items"]
        output["hasMore"] = page["hasMore"]
        if page["hasMore"]:
            output["continuation"] = {
                "provider": lane["provider"], "surface": lane["surface"], "q": lane["q"],
                "cursor": page["nextCursor"], "session": page["feedSessionId"]}
    elif status in {"busy", "rate_limited", "unavailable", "deadline"}:
        output["hasMore"] = True
        output["continuation"] = {k: lane[k] for k in ("provider","surface","q","cursor","session")}
    if retry_after is not None:
        output["retryAfterSeconds"] = retry_after
    return output


def _checked_page(lane, page):
    # Only registered adapters can supply rows. Keep the metadata contract
    # explicit so a future adapter cannot accidentally expose playback grants.
    if (not isinstance(page, dict) or page.get("provider") != lane["provider"] or
            page.get("surface") != lane["surface"] or type(page.get("hasMore")) is not bool or
            not isinstance(page.get("items"), list) or len(page["items"]) > 20):
        raise ProviderUnavailable()
    session = page.get("feedSessionId")
    if not isinstance(session, str) or str(uuid.UUID(session)) != session or (
            lane["session"] is not None and lane["session"] != session):
        raise ProviderUnavailable()
    cursor = page.get("nextCursor")
    if page["hasMore"] != (cursor is not None) or (cursor is not None and (
            not isinstance(cursor, str) or not 1 <= len(cursor) <= MAX_CURSOR_LENGTH or
            not re.fullmatch(r"[A-Za-z0-9_-]+", cursor) or cursor == lane["cursor"])):
        raise ProviderUnavailable()
    allowed = ("id", "provider", "title", "creator", "sourcePage", "mediaType", "liveState",
               "availabilityState", "playbackPolicy", "license", "licenseVerified",
               "licenseUrl", "durationMs", "source", "attribution")
    rows = []
    for row in page["items"]:
        if (not isinstance(row, dict) or row.get("playbackPolicy") != "source_page_only" or
                row.get("provider") != lane["provider"] or row.get("licenseVerified") is not False or
                not isinstance(row.get("id"), str) or not isinstance(row.get("sourcePage"), str)):
            raise ProviderUnavailable()
        rows.append({k: row[k] for k in allowed if k in row})
    return dict(page, items=rows)


def aggregate(secret, account, payload, reserve, *, deadline=_DEADLINE):
    lanes = validate(payload)
    if not callable(reserve):
        raise ProviderUnavailable()
    results, futures = {}, {}
    for lane in lanes:
        key = lane["key"]
        # Never queue unbounded work behind slow calls.
        if not _SLOTS.acquire(blocking=False):
            results[key] = _result(lane, "busy", retry_after=3)
            continue
        try:
            allowed, retry_after = reserve(lane["provider"])
            if not allowed:
                _SLOTS.release()
                results[key] = _result(lane, "rate_limited", retry_after=retry_after)
                continue
            future = _POOL.submit(discover_provider, lane["provider"], secret, account,
                surface=lane["surface"], term=lane["q"], cursor=lane["cursor"], session=lane["session"])
            future.add_done_callback(lambda _: _SLOTS.release())
            futures[future] = lane
        except Exception:
            _SLOTS.release()
            results[key] = _result(lane, "unavailable", retry_after=15)
    if futures:
        done, pending = wait(futures, timeout=deadline)
        for future in done:
            lane = futures[future]
            try:
                page = _checked_page(lane, future.result())
                results[lane["key"]] = _result(lane, "ok", page=page)
            except InvalidContinuation:
                results[lane["key"]] = _result(lane, "invalid_cursor")
            except Exception:
                results[lane["key"]] = _result(lane, "unavailable", retry_after=15)
        for future in pending:
            lane = futures[future]
            future.cancel()
            results[lane["key"]] = _result(lane, "deadline", retry_after=5)
    ordered = [results[lane["key"]] for lane in lanes]
    # Stable page-local round robin; this is not the personalized ranker.
    # Every lane also retains its complete independently paginated result.
    merged, ids, urls = [], set(), set()
    for i in range(20):
        for lane in ordered:
            if i >= len(lane["items"]):
                continue
            row = lane["items"][i]
            if row["id"] in ids or row["sourcePage"] in urls:
                continue
            ids.add(row["id"]); urls.add(row["sourcePage"])
            merged.append(dict(row, laneKey=lane["key"]))
    return {"version":1, "lanes":ordered, "items":merged,
            "hasMore":any(lane["hasMore"] for lane in ordered),
            "partial":any(lane["status"] != "ok" for lane in ordered)}


def filter_hidden_creators(result, profile):
    """Exclude explicit preferences before optional ordering, preserving cursors."""
    hidden = set((profile or {}).get("hidden_creators") or [])
    if not hidden:
        return result

    def allowed(row):
        # These metadata providers currently expose names, not verified creator IDs.
        key = str(row.get("provider") or "").strip().lower() + ":" + str(row.get("creator") or "").strip().lower()
        return key not in hidden

    return dict(result, items=[row for row in result["items"] if allowed(row)],
                lanes=[dict(lane, items=[row for row in lane["items"] if allowed(row)])
                       for lane in result["lanes"]])


def rank_batch(result, profile=None, interaction_catalogue=None):
    """Reorder complete successful lanes and the deduplicated merged page.

    Continuations, retry boundaries and upstream responses are independent of
    the ordering. Never expose the account's profile or write feed events here.
    """
    ordered = []
    for lane in result["lanes"]:
        items = lane["items"]
        if lane["status"] == "ok" and items:
            items = rank_provider_candidates(items, profile, surface=lane["surface"],
                query=lane["q"], interaction_catalogue=interaction_catalogue)
        ordered.append(dict(lane, items=items))
    # Use the same engine for the combined page, not a second set of scoring
    # weights. The original round-robin order is the stable tie-break input.
    populated = [lane for lane in ordered if lane["items"]]
    surfaces = {lane["surface"] for lane in populated}
    queries = {lane["q"] for lane in populated}
    surface = next(iter(surfaces)) if len(surfaces) == 1 else "home"
    query = next(iter(queries)) if len(queries) == 1 else ""
    merged = rank_provider_candidates(result["items"], profile, surface=surface,
        query=query, interaction_catalogue=interaction_catalogue)
    return dict(result, lanes=ordered, items=merged, ranking="shared_engine_v1")


def native_request(payload):
    """Initial joint page only; subsequent native pages retain the original API."""
    if "nativeMusic" not in payload:
        return None
    request = payload["nativeMusic"]
    if not isinstance(request, dict) or set(request) != {"q"}:
        raise ValueError("invalid native music request")
    query = request["q"]
    if not isinstance(query,str) or not 2 <= len(query.strip()) <= 100 or any(ord(c)<32 for c in query):
        raise ValueError("invalid native music query")
    return query.strip()
