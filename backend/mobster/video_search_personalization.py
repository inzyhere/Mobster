"""Opt-in account ranking using the shared server recommendation engine.

Only already ranked strict video results enter here. Never infer native
creator relationships from external publisher display names.
"""
from datetime import date

from .recommendation import engine
from .recommendation.service import adapt_profile

VIDEO_SURFACES={"home","shorts","topic","creator","search","live"}


def _upload_date(value):
    if not isinstance(value,str):
        return ""
    try:
        return date.fromisoformat(value[:10]).strftime("%Y%m%d")
    except ValueError:
        return ""


def rerank(rows, query, profile, catalogue):
    trusted = adapt_profile(profile,catalogue)
    if engine._safe_float(trusted.get("personalization_strength"),0.65)<=0:
        return list(rows)
    for key in ("followed_creators","followed_creator_ids","followed_creator_keys","creator_affinity"):
        trusted.pop(key,None)
    # Transfer only hydrated native video feedback into the search scoring
    # context. These copies never become persisted search interactions.
    trusted["feedback_events"]=[
        dict(event,surface="search",creator="",creator_id="")
        for event in trusted.get("feedback_events",[])
        if event.get("media_type")=="video" and event.get("surface") in VIDEO_SURFACES
    ]
    trusted["active_query"] = query[:100]
    # Use a distinct identity namespace; native blocks are not external IDs.
    originals = {"indexed-video:"+row["video_id"]:row for row in rows}
    prepared = [{"url":key,"title":row["title"],"uploader":"",
                 "platform":"Mobster Index","media_type":"video",
                 "thumbnail":row.get("thumbnail_url"),
                 "upload_date":_upload_date(row.get("published_at")),
                 "duration":engine._safe_int(row.get("duration"))}
                for key,row in originals.items()]
    ranked = engine.rank_candidates(prepared,trusted,surface="search")
    ordered = []
    seen = set()
    for candidate in ranked:
        key = candidate.get("url")
        if key in originals and key not in seen:
            ordered.append(originals[key])
            seen.add(key)
    ordered.extend(row for key,row in originals.items() if key not in seen)
    # Personalization can only break ties in query relevance. The original
    # candidate set and pagination are unchanged even if the model filters.
    return sorted(ordered,key=lambda row:-row["relevance_tier"])
