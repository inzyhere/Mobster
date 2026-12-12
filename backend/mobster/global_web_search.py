"""Optional, bounded general web index adapter. Never fetch result URLs."""
import json
from urllib.parse import urlsplit
from urllib.request import Request

ENDPOINT = "https://api.tavily.com/search"
QUOTA_KEY = "mobster.search.reserve_global"
MAX_RESPONSE = 1024 * 1024


class GlobalSearchUnavailable(Exception):
    pass


def search(opener, key, params):
    if params["page"] != 0 or params.get("kind") not in (None,"web"):
        raise ValueError("global provider only supports initial web listings")
    body = json.dumps({"query":params["q"],"search_depth":"basic",
        "max_results":params["limit"],"topic":"general","auto_parameters":False,
        "include_answer":False,"include_raw_content":False,"include_images":False}).encode()
    request = Request(ENDPOINT,data=body,method="POST",
        headers={"Content-Type":"application/json","Accept":"application/json",
                 "Authorization":"Bearer "+key})
    try:
        with opener.open(request,timeout=8) as response:
            if response.headers.get_content_type() != "application/json":
                raise ValueError("unexpected provider response")
            raw = response.read(MAX_RESPONSE+1)
        if len(raw)>MAX_RESPONSE:
            raise ValueError("provider response too large")
        payload=json.loads(raw)
        if not isinstance(payload,dict) or not isinstance(payload.get("results"),list):
            raise ValueError("invalid provider response")
        from .search_gateway import safe_url
        results,seen=[],set()
        for row in payload["results"][:params["limit"]]:
            if not isinstance(row,dict) or not safe_url(row.get("url")):
                continue
            url=row["url"]
            if url in seen:
                continue
            seen.add(url)
            title=row.get("title")
            snippet=row.get("content")
            domain=urlsplit(url).hostname
            results.append({"url":url,"domain":domain,
                "title":title[:512] if isinstance(title,str) else domain,
                "snippet":snippet[:300] if isinstance(snippet,str) else "",
                "content_type":"web","alternate_sources":[],"source_label":"Tavily Web"})
        return {"query":params["q"],"page":0,"has_more":False,
                "results":results,"source_label":"Tavily Web"}
    except Exception:
        # Never log upstream error bodies, keys, or user queries.
        raise GlobalSearchUnavailable() from None
