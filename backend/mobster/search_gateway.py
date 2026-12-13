"""A bounded public search route forwarding only to the co-located Rust node."""
from __future__ import annotations

import json
from threading import BoundedSemaphore
from urllib.error import HTTPError
from urllib.parse import parse_qs, urlencode, urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, ProxyHandler, Request
from .video_search import indexed_rows, peertube_page, archive_page, rank, gather

MAX_RESPONSE = 2 * 1024 * 1024
NODE_SEARCH = "http://127.0.0.1:8787/v1/search"


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def parse_search(raw):
    if not isinstance(raw, str) or len(raw) > 8192:
        raise ValueError("invalid search parameters")
    params = parse_qs(raw, keep_blank_values=True, strict_parsing=True,
                     max_num_fields=4, errors="strict")
    if set(params) - {"q","page","limit","kind"} or any(len(v) != 1 for v in params.values()):
        raise ValueError("invalid search parameters")
    q = params.get("q", [""])[0]
    if not q.strip() or len(q) > 512 or any(ord(ch) < 32 for ch in q):
        raise ValueError("invalid search query")
    page = int(params.get("page", ["0"])[0])
    limit = int(params.get("limit", ["10"])[0])
    kind = params.get("kind", [""])[0]
    if not 0 <= page <= 100 or not 1 <= limit <= 20 or kind not in ("","web","video","suggest"):
        raise ValueError("invalid search bounds")
    result = {"q":q,"page":page,"limit":limit}
    if kind:
        result["kind"] = kind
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
    def __init__(self, application, *, enabled=False):
        self.application = application
        self.enabled = enabled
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

    def __call__(self, environ, start_response):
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
            def local(count):
                local_params=dict(params,kind="video",limit=count)
                request=Request(NODE_SEARCH+"?"+urlencode(local_params),headers={"Accept":"application/json"})
                with self.opener.open(request,timeout=2.0) as response:
                    raw=response.read(MAX_RESPONSE+1)
                if len(raw)>MAX_RESPONSE: raise ValueError("oversized index response")
                payload=validate_response(raw,local_params)
                return indexed_rows(payload),payload["has_more"]
            if params.get("kind")=="suggest":
                # Suggestions never consume external provider requests.
                try: rows,_=local(limit)
                except Exception: rows=[]
                return self.reply(start_response,"200 OK",{"query":query,"page":page,
                    "has_more":False,"results":rank(query,rows),"source_label":"Mobster Video Search"})
            # Fixed allocation preserves every lane's page boundary: no ranked
            # overflow is silently discarded. Low limits use the index alone.
            if limit<3:
                lanes=[("index",lambda:local(limit))]
            else:
                each=limit//3
                lanes=[("index",lambda:local(limit-2*each)),
                    ("peertube",lambda:peertube_page(self.opener,query,page,each)),
                    ("archive",lambda:archive_page(self.opener,query,page,each))]
            completed,failed=gather(lanes)
            if not completed:
                return self.reply(start_response,"503 Service Unavailable",{"code":"search_unavailable"})
            rows=[row for batch,_ in completed for row in batch]
            return self.reply(start_response,"200 OK",{"query":query,"page":page,
                "has_more":page<100 and any(more for _,more in completed),
                "results":rank(query,rows),"partial":bool(failed),
                "source_label":"Mobster Video Search"})
        except HTTPError as exc:
            if exc.code == 400:
                return self.reply(start_response,"400 Bad Request",{"code":"invalid_search"})
            return self.reply(start_response,"503 Service Unavailable",{"code":"search_unavailable"})
        except Exception:
            return self.reply(start_response,"503 Service Unavailable",{"code":"search_unavailable"})
        finally:
            self.slots.release()
