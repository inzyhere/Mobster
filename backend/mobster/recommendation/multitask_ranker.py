"""Bounded local multi-objective ranking inspired by published YouTube research.

These are smoothed empirical signals, not a trained YouTube model. Missing
feedback is unknown, not a dislike; repeated progress ticks are collapsed.
"""
import math
import time
try:
    from .temporal_interests import timestamp, decay, DAY
except ImportError:
    from temporal_interests import timestamp, decay, DAY
from collections import defaultdict


def _number(value):
    try:
        n = float(value)
        return n if math.isfinite(n) else 0.0
    except (ValueError, TypeError, OverflowError):
        return 0.0


def build_outcomes(profile, surface, tokenize, *, now=None):
    now = time.time() if now is None else now
    events = profile.get("feedback_events") or []
    rows = {}
    for event in events[-600:]:
        if not isinstance(event, dict) or event.get("surface", "home") != surface:
            continue
        url = event.get("url")
        if not isinstance(url, str) or not url:
            continue
        r = rows.setdefault(url, {"terms": set(), "start": False, "exposed": False,
                                 "watch": 0., "duration": 0., "complete": False,
                                 "reaction": None, "satisfaction": None,
                                 "saved": False, "rejected": False, "skip": False, "dates": {}})
        r["terms"].update(tokenize(event.get("title"))[:24])
        kind = event.get("type")
        # Freshness is objective-specific: a new impression must not refresh
        # an old like, and a progress tick must not refresh satisfaction.
        stamp = timestamp(event.get("at"), now)
        slots = {
            "watch_start": ("choice",), "watch_duration": ("choice","retention"),
            "watch_complete": ("choice","retention"), "swipe_away": ("choice",),
            "like": ("satisfaction","acceptance"), "dislike": ("satisfaction","acceptance"),
            "save": ("satisfaction","acceptance"), "satisfied": ("satisfaction","acceptance"),
            "not_satisfied": ("satisfaction","acceptance"), "not_interested": ("acceptance",),
        }.get(kind, ())
        if stamp is not None:
            for slot in slots:
                r["dates"][slot] = max(stamp, r["dates"].get(slot,stamp))
        r["duration"] = max(r["duration"], _number(event.get("duration")))
        if kind == "impression":
            r["exposed"] = True
        elif kind == "watch_start":
            r["start"] = True
        elif kind == "watch_duration":
            r["watch"] = max(r["watch"], _number(event.get("value")))
            r["start"] |= r["watch"] > 0
        elif kind == "watch_complete":
            r["complete"] = r["start"] = True
        elif kind in ("like", "dislike"):
            r["reaction"] = kind
        elif kind in ("unlike", "undislike"):
            if r["reaction"] == kind[2:]:
                r["reaction"] = None
        elif kind == "save":
            r["saved"] = True
        elif kind == "unsave":
            r["saved"] = False
        elif kind in ("satisfied", "not_satisfied"):
            r["satisfaction"] = kind == "satisfied"
        elif kind == "undo_satisfaction":
            r["satisfaction"] = None
        elif kind == "not_interested":
            r["rejected"] = True
        elif kind == "undo_not_interested":
            r["rejected"] = False
        elif kind == "swipe_away":
            r["skip"] = True
    # Each term estimates separate objectives using only observed outcomes.
    # Fractional evidence and Bayesian-style smoothing reduce small-sample noise.
    stats = defaultdict(lambda: defaultdict(lambda: [0., 0.]))
    for r in rows.values():
        if not r["terms"]:
            continue
        ratio = min(1., r["watch"] / r["duration"]) if r["duration"] > 0 else None
        values = {}
        if r["start"] or (r["exposed"] and r["skip"]):
            values["choice"] = float(r["start"])
        if r["complete"]:
            values["retention"] = 1.
        elif ratio is not None and r["watch"] > 0:
            values["retention"] = ratio
        if r["satisfaction"] is not None:
            values["satisfaction"] = float(r["satisfaction"])
        elif r["reaction"] is not None:
            values["satisfaction"] = float(r["reaction"] == "like")
        elif r["saved"]:
            values["satisfaction"] = 1.
        if r["rejected"] or r["reaction"] == "dislike" or r["satisfaction"] is False:
            values["acceptance"] = 0.
        elif r["satisfaction"] is True or r["reaction"] == "like" or r["saved"]:
            values["acceptance"] = 1.
        weight = 1. / math.sqrt(len(r["terms"]))
        for term in r["terms"]:
            for objective, value in values.items():
                pair = stats[term][objective]
                stamp = r["dates"].get(objective)
                # Unknown historical timestamps retain neutral prior weighting
                # for backward compatibility; known older outcomes decay.
                evidence_weight = weight * (decay(stamp,now,30*DAY) if stamp is not None else 1.)
                pair[0] += evidence_weight * value
                pair[1] += evidence_weight
    return stats


def outcome_score(item, stats, tokenize):
    # Aggregate matching evidence, with a neutral prior for unseen topics.
    totals = defaultdict(lambda: [0., 0.])
    for term in set(tokenize(item.get("title"))[:24]):
        for objective, pair in stats.get(term, {}).items():
            totals[objective][0] += pair[0]
            totals[objective][1] += pair[1]
    estimates = {name: (success + 2.) / (count + 4.)
                 for name, (success, count) in totals.items()}
    choice = estimates.get("choice", .5)
    retention = estimates.get("retention", .5)
    satisfaction = estimates.get("satisfaction", .5)
    acceptance = estimates.get("acceptance", .5)
    # A normalized expected-consumption proxy, not raw minutes: avoid giving
    # long videos an automatic advantage. Satisfaction has the largest weight.
    return (1.2 * (choice * retention - .25)
            + 2.0 * (satisfaction - .5)
            + 1.4 * (acceptance - .5))
