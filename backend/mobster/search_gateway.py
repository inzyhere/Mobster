"""Bounded first-party video search with public metadata retrieval lanes."""
from __future__ import annotations

import json
import logging
import re
import time
import uuid
from contextlib import nullcontext
from threading import BoundedSemaphore
from concurrent.futures import FIRST_COMPLETED, TimeoutError as FutureTimeout, wait
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
from .video_search import indexed_rows, rank, rank_discoveries, gather, identity, surface_publishers
from .video_search_cursor import VideoSearchCursor, InvalidVideoCursor, MAX_CURSOR, MAX_PAGE

MAX_RESPONSE = 2 * 1024 * 1024
LIVE_WAIT_SECONDS = 3.0
NODE_SEARCH = "http://127.0.0.1:8787/v1/search"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_search(raw):
    if not isinstance(raw, str) or len(raw) > 8192:
        raise ValueError("invalid search parameters")
    params = parse_qs(raw, keep_blank_values=True, strict_parsing=True,
                     max_num_fields=6, errors="strict")
    if set(params) - {"q","page","limit","kind","cursor","personalized"} or any(len(v) != 1 for v in params.values()):
        raise ValueError("invalid search parameters")
    q = params.get("q", [""])[0]
    if not q.strip() or len(q) > 512 or any(ord(ch) < 32 for ch in q):
        raise ValueError("invalid search query")
    page = int(params.get("page", ["0"])[0])
    limit = int(params.get("limit", ["10"])[0])
    kind = params.get("kind", [""])[0]
    if (not 0 <= page <= 100 or not 1 <= limit <= 20
            or kind not in ("","web","video","suggest","refresh") or (kind=="refresh" and page)):
        raise ValueError("invalid search bounds")
    result = {"q":q,"page":page,"limit":limit}
    if kind:
        result["kind"] = kind
    personalized = params.get("personalized", ["0"])[0]
    if personalized not in ("0","1") or (personalized=="1" and kind=="suggest"):
        raise ValueError("invalid personalization mode")
    result["personalized"] = personalized=="1"
    if "cursor" in params:
        cursor=params["cursor"][0]
        if not 1<=len(cursor)<=MAX_CURSOR or page==0 or kind=="suggest":
            raise ValueError("invalid search cursor")
        result["cursor"]=cursor
    return result


def safe_url(value):
    if not isinstance(value,str) or not 1 <= len(value) <= 2048 or any(ch.isspace() or ord(ch) < 32 or ch == chr(92) for ch in value):
        return False
    try:
        parsed = urlsplit(value)
        return (parsed.scheme in ("http","https") and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None)
    except ValueError:
        return False


def validate_response(raw, params):
    payload = json.loads(raw)
    if (not isinstance(payload,dict) or payload.get("query") != params["q"]
            or type(payload.get("page")) is not int or payload["page"] != params["page"]
            or type(payload.get("has_more")) is not bool
            or not isinstance(payload.get("results"),list)
            or len(payload["results"]) > params["limit"]):
        raise ValueError("incompatible search response")
    results = []
    for item in payload["results"]:
        if not isinstance(item,dict) or not safe_url(item.get("url")):
            raise ValueError("invalid search result")
        row = {}
        for field in ("title","url","domain","snippet","content_type","video_description",
                      "thumbnail_url","duration","published_at"):
            value = item.get(field)
            if value is not None and not isinstance(value,str):
                raise ValueError("invalid search metadata")
            row[field] = value
        if row["thumbnail_url"] and not safe_url(row["thumbnail_url"]):
            row["thumbnail_url"] = None
        alternates = item.get("alternate_sources",[])
        if not isinstance(alternates,list):
            raise ValueError("invalid alternate sources")
        row["alternate_sources"] = [
            {"url": a["url"],"title": str(a.get("title") or "")[:512],
             "domain": str(a.get("domain") or "")[:255]}
            for a in alternates[:10] if isinstance(a,dict) and safe_url(a.get("url"))
        ]
        results.append(row)
    return {"query":params["q"],"page":params["page"],
            "has_more":payload["has_more"],"results":results}


class SearchGateway:
    def __init__(self, application, *, enabled=False, index_connection_factory=None, rust_enabled=True, cursor_secret=None, authenticate_bearer=None, profile_loader=None, vector_enabled=False, semantic=None, safe_only=False, discovery=None, live_wait=False, public_index=False):
        self.application = application
        self.authenticate_bearer = authenticate_bearer
        self.profile_loader = profile_loader
        self.vector_enabled = vector_enabled
        self.semantic = semantic
        self.enabled = enabled
        self.index_connection_factory = index_connection_factory
        self.safe_only = safe_only or public_index
        self.index_policy = {'public_index': True} if public_index else ({'safe_only': True} if safe_only else {})
        self.discovery = discovery if self.safe_only else None
        self.live_wait = live_wait
        # The legacy Rust lane has no persisted review metadata. It must not
        # bypass the general-audience policy, including suggestions.
        self.rust_enabled = rust_enabled and not self.safe_only
        self.cursor_codec=VideoSearchCursor(cursor_secret) if cursor_secret is not None else None
        self.slots = BoundedSemaphore(4)
        # No environment proxies, redirects, credentials or caller-selected host.
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    @staticmethod
    def reply(start_response, status, data, extra=()):
        body = json.dumps(data,separators=(",",":"),ensure_ascii=True).encode("utf-8")
        start_response(status,[("Content-Type","application/json"),
            ("Cache-Control","no-store"),("X-Content-Type-Options","nosniff"),
            ("Content-Length",str(len(body))),*extra])
        return [body]

    def _history(self, environ, start_response):
        if not self.enabled or not self.index_connection_factory or not self.authenticate_bearer:
            return self.reply(start_response,"503 Service Unavailable",{"code":"history_unavailable"})
        method=environ.get("REQUEST_METHOD")
        if method not in ("GET","POST"):
            return self.reply(start_response,"405 Method Not Allowed",{"code":"method_not_allowed"},[("Allow","GET, POST")])
        auth=environ.get("HTTP_AUTHORIZATION","")
        match=re.fullmatch(r"Bearer\s+([^\s]+)",auth,flags=re.IGNORECASE) if len(auth)<=8192 else None
        try:
            if not match: raise ValueError()
            owner=str(uuid.UUID(str(self.authenticate_bearer(match.group(1)))))
        except Exception:
            return self.reply(start_response,"401 Unauthorized",{"code":"invalid_authorization"})
        from .video_search_history import MAX_BODY,parse_action,read_history,change_history
        if environ.get("QUERY_STRING",""):
            return self.reply(start_response,"400 Bad Request",{"code":"invalid_history_request"})
        if method=="POST":
            try:
                if environ.get("CONTENT_TYPE","").split(";")[0].strip().lower()!="application/json":
                    raise ValueError()
                size=int(environ.get("CONTENT_LENGTH",""))
                if not 1<=size<=MAX_BODY: raise ValueError()
                raw=environ["wsgi.input"].read(size)
                if len(raw)!=size: raise ValueError()
                action,query=parse_action(raw)
            except (ValueError,KeyError,TypeError,UnicodeError):
                return self.reply(start_response,"400 Bad Request",{"code":"invalid_history_request"})
        try:
            with self.index_connection_factory() as db:
                with db.cursor() as cur:
                    if method=="GET": cur.execute("SET TRANSACTION READ ONLY")
                    cur.execute("SET LOCAL statement_timeout='1500ms'")
                result=read_history(db,owner) if method=="GET" else change_history(db,owner,action,query)
            return self.reply(start_response,"200 OK",result)
        except Exception:
            return self.reply(start_response,"503 Service Unavailable",{"code":"history_unavailable"})

    def _home_feed(self, environ, start_response):
        # A worker can restart with a durable backlog and no new searches.
        # The feed owns validation, authentication and its entire response.
        successful = False

        def tracked(status, headers, *args):
            nonlocal successful
            successful = status.startswith("200 ")
            return start_response(status, headers, *args)

        response = self.application(environ, tracked)
        try:
            for chunk in response:
                yield chunk
        finally:
            close = getattr(response, "close", None)
            if callable(close):
                close()
        # Aborted and failed responses never reach startup. The existing
        # per-process start lock coalesces feed and search traffic. No feed
        # data is passed and a running worker keeps its normal sleep interval.
        if successful:
            try:
                self.discovery.start()
            except Exception as error:
                logging.warning("Video maintenance deferred stage=home error=%s",
                                type(error).__name__)

    def __call__(self, environ, start_response):
        if environ.get("PATH_INFO") == "/search":
            from .privacy_tracing import trace_stage
            with trace_stage("search.dispatch"):
                return self._dispatch(environ, start_response)
        return self._dispatch(environ, start_response)

    def _dispatch(self, environ, start_response):
        if (self.enabled and self.discovery is not None
                and environ.get("PATH_INFO") == "/feed" and environ.get("REQUEST_METHOD") == "GET"):
            query = parse_qs(environ.get("QUERY_STRING", ""), keep_blank_values=True)
            if query.get("surface", ["home"]) == ["home"] and "creatorId" not in query:
                return self._home_feed(environ, start_response)
        if environ.get("PATH_INFO")=="/search/history":
            return self._history(environ,start_response)
        if environ.get("PATH_INFO") != "/search":
            return self.application(environ,start_response)
        if environ.get("REQUEST_METHOD") != "GET":
            return self.reply(start_response,"405 Method Not Allowed",
                              {"code":"method_not_allowed"},[("Allow","GET")])
        if not self.enabled:
            return self.reply(start_response,"503 Service Unavailable",{"code":"search_unavailable"})
        try:
            params = parse_search(environ.get("QUERY_STRING",""))
        except (ValueError,UnicodeError):
            return self.reply(start_response,"400 Bad Request",{"code":"invalid_search"})
        if not self.slots.acquire(blocking=False):
            return self.reply(start_response,"503 Service Unavailable",{"code":"search_busy"},
                              [("Retry-After","2")])
        try:
            query,page,limit=params["q"],params["page"],params["limit"]
            owner = None
            if params["personalized"]:
                if not self.authenticate_bearer or not self.profile_loader or not self.cursor_codec:
                    return self.reply(start_response,"503 Service Unavailable",{"code":"personalization_unavailable"})
                auth = environ.get("HTTP_AUTHORIZATION","")
                match = re.fullmatch(r"Bearer\s+([^\s]+)",auth,flags=re.IGNORECASE) if len(auth)<=8192 else None
                try:
                    if not match: raise ValueError()
                    owner = str(uuid.UUID(str(self.authenticate_bearer(match.group(1)))))
                except Exception:
                    return self.reply(start_response,"401 Unauthorized",{"code":"invalid_authorization"})
            def local(count,position):
                local_params={"q":query,"page":position,"kind":"primary_video","limit":count}
                request=Request(NODE_SEARCH+"?"+urlencode(local_params),headers={"Accept":"application/json"})
                with self.opener.open(request,timeout=2.0) as response:
                    raw=response.read(MAX_RESPONSE+1)
                if len(raw)>MAX_RESPONSE: raise ValueError("oversized index response")
                payload=validate_response(raw,local_params)
                return indexed_rows(payload),payload["has_more"]
            discovery_state = "idle"
            recheck_after = None
            refresh = params.get("kind") == "refresh"
            submitted = not refresh and params.get("kind") != "suggest"
            embedding_wait = None
            pending = None
            live_ids = set()
            def durable(count,position):
                nonlocal discovery_state, recheck_after, embedding_wait
                from .video_index import search_index, verified_discoveries
                ticket = future = change = first_watch = None
                first = self.discovery is not None and not page and not position and submitted

                def retrieve(db):
                    nonlocal live_ids
                    live_ids = set()
                    # Fresh web identities can surface even when the local full-text
                    # query misses them or fills its first window with other hits.
                    live = []
                    if (self.discovery is not None and self.index_policy.get('public_index')
                            and not position and (not page or pending) and (submitted or refresh)):
                        try:
                            keys = self.discovery.recent_keys(query)
                            if keys:
                                with db.transaction():
                                    live = verified_discoveries(db, keys)
                        except Exception as error:
                            logging.warning('Discovery recall unavailable=%s', type(error).__name__)
                            if pending:
                                # A failed read is not withdrawal or expiry. Preserve
                                # the signed continuation until evidence can be read.
                                raise
                        try:
                            with db.transaction():
                                catalogue = self.discovery.recent_catalogue(db, query)
                                live = list(catalogue) + live
                        except Exception as error:
                            logging.warning('Public catalogue recall unavailable=%s', type(error).__name__)
                            if pending:
                                raise
                    try:
                        with db.transaction() if live else nullcontext():
                            cached, more = search_index(db,query,position,count,**self.index_policy,
                                **({'suggestions':True} if params.get('kind')=='suggest' else {}))
                    except Exception:
                        if not live or pending:
                            raise
                        logging.warning('Lexical cache unavailable during live recall')
                        cached, more = [], True
                    if not live:
                        return cached, more
                    # Keep original verified rows (including description evidence)
                    # for the shared ranker. Never score search-engine snippets.
                    # Lookup identities bypass the index's all-term predicate.
                    # Partial titles must not end an empty search prematurely.
                    eligible = rank_discoveries(query, live)
                    if page:
                        # Reauthorize only local, still-current evidence. A later
                        # batch for the same query cannot enter this continuation.
                        eligible = [r for r in eligible if
                                    self.cursor_codec.fingerprint(scope,r['video_id']) in pending]
                    by_url = {r['url']:r for r in reversed(live)}
                    fresh = [by_url[r['url']] for r in eligible]
                    live_ids = {r['video_id'] for r in eligible}
                    if not self.cursor_codec:
                        fresh = fresh[:max(0,count-len(cached))]
                    return fresh + cached, more
                with self.index_connection_factory() as db:
                    if first:
                        # One checkout for reservation and the first cache read.
                        # The outermost transaction commits the ticket before
                        # launching asynchronous network work; no demand lock
                        # persists into the retrieval or a live wait.
                        try:
                            with db.transaction():
                                discovery_state, ticket = self.discovery.consider(db, query)
                            if ticket:
                                self.discovery.start()
                                if self.live_wait:
                                    first_watch = self.discovery.watch_checkpoint()
                                    if self.semantic and "semantic" in names:
                                        change = self.discovery.embedding_checkpoint()
                                future = self.discovery.dispatch(ticket)
                                if future is None:
                                    discovery_state = "unavailable"
                        except Exception as error:
                            logging.warning('Discovery start unavailable=%s',type(error).__name__)
                            discovery_state = "unavailable"
                    with db.cursor() as cur:
                        if refresh:
                            cur.execute("SET TRANSACTION READ ONLY")
                        cur.execute("SET LOCAL statement_timeout='1500ms'")
                    if refresh and self.discovery and not position:
                        # Read progress before results so a commit which clears
                        # the last pending job is visible in the index read.
                        try:
                            with db.transaction():
                                discovery_state, recheck_after = self.discovery.progress(db,query)
                        except Exception as error:
                            logging.warning('Discovery refresh unavailable=%s',type(error).__name__)
                            discovery_state = 'unavailable'
                    result = retrieve(db)
                    if (self.safe_only and page==0 and position==0 and count>=3
                            and submitted and (not self.discovery or ticket)):
                        from .video_discovery_topics import record_gap
                        record_gap(db,query,len(result[0]))
                if first and future is not None:
                    try:
                        # Empty first-page requests can collect newly committed
                        # verified hits within a bounded latency budget. Never
                        # delay a cache hit, and never serve unverified hints.
                        if self.live_wait and not rank(query, result[0]):
                            until = min(deadline - 1.8, time.monotonic() + LIVE_WAIT_SECONDS)
                            # A fast publisher may commit while a slower lookup
                            # is still running. Spend at most one of the three
                            # reads on that signal. No connection during waits.
                            if first_watch is not None and not future.done():
                                wait((first_watch, future), timeout=max(0, until-time.monotonic()),
                                     return_when=FIRST_COMPLETED)
                            outcome = 'discovering'
                            for attempt in range(3):
                                early = (attempt == 0 and first_watch is not None
                                         and first_watch.done() and not future.done())
                                if not early and outcome == 'discovering':
                                    try:
                                        outcome = future.result(timeout=max(0, until-time.monotonic()))
                                    except FutureTimeout:
                                        outcome = 'discovering'
                                    if outcome in ('complete','partial','limited','unavailable','discovering'):
                                        discovery_state = outcome
                                    if change is not None and outcome == 'partial':
                                        embedding_wait = (change, until)
                                checkpoint = (self.discovery.watch_checkpoint()
                                              if ticket and outcome == 'partial' else None)
                                if deadline-time.monotonic() < 1.5:
                                    break
                                with self.index_connection_factory() as db:
                                    with db.cursor() as cur:
                                        cur.execute("SET TRANSACTION READ ONLY")
                                        cur.execute("SET LOCAL statement_timeout='1000ms'")
                                    if ticket and outcome == 'partial':
                                        try:
                                            with db.transaction():
                                                discovery_state = self.discovery.status(db,ticket[0])
                                        except Exception as error:
                                            logging.warning('Discovery progress unavailable=%s',type(error).__name__)
                                            discovery_state = 'partial'
                                    result = retrieve(db)
                                remaining = until - time.monotonic()
                                if early and remaining > 0:
                                    # An unrelated worker may have signalled.
                                    # Preserve the remaining wait for this query.
                                    if result[0] and rank(query, result[0]):
                                        break
                                    continue
                                if (result[0] or result[1] or discovery_state != 'discovering'
                                        or not checkpoint or remaining <= 0 or attempt == 2):
                                    break
                                # Never keep a connection checked out during I/O.
                                wait((checkpoint,), timeout=remaining)
                    except Exception as error:
                        logging.warning('Video discovery dispatch failed=%s', type(error).__name__)
                        discovery_state = "unavailable"
                return result
            index_lanes=[]
            if self.index_connection_factory is not None:
                index_lanes.append(("index",durable))
            if self.rust_enabled:
                index_lanes.append(("rust",local))
            if params.get("kind")=="suggest":
                # Suggestions never consume external provider requests.
                if not index_lanes: rows=[]
                else:
                    completed,_=gather([(name,lambda fn=fn:fn(limit,0)) for name,fn in index_lanes],deadline=2.5)
                    rows=rank(query,[r for batch,_ in completed.values() for r in batch],suggestions=True)[:limit]
                return self.reply(start_response,"200 OK",{"query":query,"page":page,
                    "has_more":False,"results":rows,"source_label":"Mobster Video Search"})
            # Only current publisher records enter ranking, including live matches.
            retrieval=list(index_lanes)
            # Rehearsal-only optional lane: never replace the base lexical lane,
            # never consume autocomplete or explicit episode requests.
            from .video_search import episode
            if self.vector_enabled and self.index_connection_factory is not None and not episode(query) and limit>=2:
                def vector(count,position):
                    from .video_search_vectors import recall
                    with self.index_connection_factory() as db:
                        with db.cursor() as cur:
                            cur.execute("SET LOCAL statement_timeout='1500ms'")
                        return recall(db,query,position,count,**self.index_policy)
                retrieval.append(("vector",vector))
            if self.semantic is not None and self.index_connection_factory is not None and not episode(query) and limit>=2:
                def semantic(count,position):
                    from .video_semantic_search import recall
                    encoder,threshold=self.semantic
                    with self.index_connection_factory() as db:
                        with db.cursor() as cur:
                            cur.execute("SET LOCAL statement_timeout='1500ms'")
                        return recall(db,encoder,threshold,query,position,count,**self.index_policy)
                retrieval.append(("semantic",semantic))
            if not retrieval:
                return self.reply(start_response,"503 Service Unavailable",{"code":"index_unavailable"})
            # Fixed allocation preserves lane pagination and total result bounds.
            retrieval=retrieval[:limit]
            names=[name for name,_ in retrieval]
            scope=self.cursor_codec.scope(query,limit,names,owner=owner) if self.cursor_codec else None
            state=VideoSearchCursor.initial(names,page)
            seen=[]
            if "cursor" in params:
                if not self.cursor_codec:
                    raise InvalidVideoCursor("cursor unavailable")
                state,seen,pending=self.cursor_codec.resolve_window(params["cursor"],scope,page,names)
            each=limit//len(retrieval); extra=limit%len(retrieval)
            # Skip empty or duplicate-only retrieval windows without changing the
            # public page number. All attempts share the normal time budget.
            deadline=time.monotonic()+6.5
            duplicates_suppressed=0
            skipped_windows=0
            skipped_empty_windows=0
            partial=False
            ranked=[]
            following=state
            known=set(seen)
            next_pending=None
            observed_hosts = set()
            for attempt in range(3):
                lanes=[(name,lambda fn=fn,count=each+(i<extra),pos=following[name][0]:fn(count,pos))
                       for i,(name,fn) in enumerate(retrieval) if not following[name][2]]
                remaining=deadline-time.monotonic()
                if not lanes or remaining<=0:
                    break
                completed,failed=gather(lanes,deadline=remaining)
                if not completed:
                    if attempt==0:
                        return self.reply(start_response,"503 Service Unavailable",{"code":"search_unavailable"})
                    partial=True
                    break
                # The first semantic read races the publisher commit. If all
                # lanes were empty, use only the original live-wait remainder
                # for a single read of the same semantic window. No provider
                # request, database connection while waiting, or cursor advance.
                if (attempt == 0 and embedding_wait is not None and not failed
                        and 'semantic' in completed and not any(batch or more for batch,more in completed.values())):
                    change, until = embedding_wait
                    cutoff = min(deadline,until)
                    if change.wait(max(0,cutoff-time.monotonic())):
                        left = cutoff-time.monotonic()
                        if left > 0:
                            retry, _ = gather([(name,fn) for name,fn in lanes if name=='semantic'],deadline=left)
                            completed.update(retry)
                rows=[row for batch,_ in completed.values() for row in batch]
                previous_window = following
                following=VideoSearchCursor.advance(following,completed)
                partial=partial or bool(failed)
                semantic_keys={identity(item["url"]) for item in completed.get("semantic",([],False))[0]}
                ranked=rank(query,rows,semantic_keys=semantic_keys) if semantic_keys else rank(query,rows)
                if self.index_policy.get('public_index'):
                    observed_hosts.update(item['domain'].removeprefix('www.') for item in ranked)
                removed=0
                if self.cursor_codec:
                    unique=[]
                    for item in ranked:
                        tag=self.cursor_codec.fingerprint(scope,item["video_id"])
                        if tag in known:
                            removed+=1
                            continue
                        unique.append(item)
                        known.add(tag)
                    ranked=surface_publishers(query,unique) if self.index_policy.get('public_index') else unique
                    if pending and 'index' not in completed and not following['index'][2]:
                        # A failed local retrieval has not consumed the live window.
                        next_pending=[t for t in pending if t not in known]
                    if len(ranked) > limit:
                        # Replay the unchanged offsets for displaced cached hits.
                        # Carry only scoped fingerprints of remaining live rows,
                        # never URLs, query text or expired catalogue evidence.
                        next_pending=[self.cursor_codec.fingerprint(scope,item['video_id'])
                                      for item in ranked[limit:] if item['video_id'] in live_ids]
                        ranked = ranked[:limit]
                        for name in completed:
                            following[name] = previous_window[name]
                duplicates_suppressed+=removed
                more=page<MAX_PAGE and any(not v[2] for v in following.values())
                if ranked or not self.cursor_codec or not more or failed or attempt==2:
                    break
                if deadline-time.monotonic()<0.25:
                    break
                if removed:
                    skipped_windows+=1
                else:
                    skipped_empty_windows+=1
            more=page<MAX_PAGE and any(not v[2] for v in following.values())
            personalized = False
            if owner is not None and ranked:
                try:
                    from .video_search_personalization import rerank
                    profile,catalogue = self.profile_loader(owner)
                    ranked = rerank(ranked,query,profile,catalogue)
                    if self.index_policy.get('public_index'):
                        ranked = surface_publishers(query,ranked)
                    personalized = True
                except Exception:
                    # A failed account profile must never break base video retrieval.
                    personalized = False
            next_cursor=None
            if more and self.cursor_codec:
                emitted=[self.cursor_codec.fingerprint(scope,item["video_id"]) for item in ranked]
                next_cursor=self.cursor_codec.issue(scope,page+1,following,seen=[*seen,*emitted],
                                                    pending=next_pending)
            if self.index_policy.get('public_index'):
                # Count only; do not log query, URL, user ID, or domain names.
                displayed = [item['domain'].removeprefix('www.') for item in ranked]
                logging.getLogger('gunicorn.error').info(
                    'Video search coverage page=%d refresh=%s ranked_hosts=%d '
                    'served_hosts=%d top5_hosts=%d rows=%d continuation=%s partial=%s',
                    page, refresh, len(observed_hosts), len(set(displayed)),
                    len(set(displayed[:5])), len(displayed), more, partial)
            return self.reply(start_response,"200 OK",{"query":query,"page":page,
                "personalized":personalized,"duplicates_suppressed":duplicates_suppressed,
                "skipped_duplicate_windows":skipped_windows,
                "skipped_empty_windows":skipped_empty_windows,
                "has_more":more,"next_cursor":next_cursor,
                "discovery":discovery_state,
                "recheck_after_seconds":recheck_after if not ranked and not more else None,
                "results":ranked,"partial":partial or discovery_state in ("discovering","partial","unavailable")
                    or any(v[1] for v in following.values()),
                "source_label":"Mobster Video Search"})
        except InvalidVideoCursor:
            return self.reply(start_response,"400 Bad Request",{"code":"invalid_search_cursor"})
        except HTTPError as exc:
            if exc.code == 400:
                return self.reply(start_response,"400 Bad Request",{"code":"invalid_search"})
            return self.reply(start_response,"503 Service Unavailable",{"code":"search_unavailable"})
        except Exception:
            return self.reply(start_response,"503 Service Unavailable",{"code":"search_unavailable"})
        finally:
            self.slots.release()
