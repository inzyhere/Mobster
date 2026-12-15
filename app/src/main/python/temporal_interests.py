"""Time-aware, reversible interest signals shared by Android and server.

Separate session-like (last 2 hours) and longer-term (30 day half-life)
signals. No session identifiers or new telemetry are required. This is a
bounded ranking residual, not a replacement for explicit content blocks.
"""
import math
import time
from collections import defaultdict

DAY = 86400.0
RECENT = 2 * 3600.0
MAX_EVENTS = 500
MAX_TERMS = 24


def _number(value):
    try:
        result = float(value)
        return result if math.isfinite(result) else 0.
    except (TypeError, ValueError, OverflowError):
        return 0.


def timestamp(value, now):
    at = _number(value)
    if at >= 10_000_000_000:
        at /= 1000.
    return at if 0 < at <= now + 60. else None


def decay(at, now, half_life):
    return 2. ** (-max(0., now - at) / half_life) if at is not None else .25


def interest_signals(profile, surface, tokenize, *, now=None):
    now = time.time() if now is None else now
    events = profile.get("feedback_events") or []
    rows = {}
    # Keep state separate per item and surface; undo reverses the same state,
    # and a like replaces a dislike rather than accumulating opposite reactions.
    for index, event in enumerate(events[-MAX_EVENTS:]):
        if not isinstance(event, dict):
            continue
        event_surface = event.get("surface") or "home"
        if event_surface == "videos":
            event_surface = "home"
        same = event_surface == surface
        if not same and {event_surface, surface} != {"home", "shorts"}:
            continue
        key = event.get("url")
        if not isinstance(key, str) or not key:
            continue
        kind = event.get("type")
        at = timestamp(event.get("at"), now)
        row = rows.setdefault((key, event_surface), {"terms": (), "signals": {}, "same": same})
        if event.get("title"):
            row["terms"] = tuple(dict.fromkeys(tokenize(event["title"])))[:MAX_TERMS]
        signals = row["signals"]
        slot, weight = None, 0.
        if kind in ("like", "dislike"):
            slot, weight = "reaction", 3. if kind == "like" else -4.
        elif kind in ("satisfied", "not_satisfied"):
            slot, weight = "satisfaction", 4. if kind == "satisfied" else -5.
        elif kind == "not_interested":
            slot, weight = "rejection", -6.
        elif kind == "save":
            slot, weight = "save", 2.
        elif kind in ("watch_complete", "replay", "watch_duration"):
            watched, duration = _number(event.get("value")), _number(event.get("duration"))
            if kind != "watch_duration" or watched >= 20 or (duration > 0 and watched >= 5 and watched >= duration * .5):
                slot, weight = "watch", 1.5
        elif kind == "swipe_away":
            slot, weight = "skip", -.5
        elif kind == "share_intent":
            slot, weight = "share", 1.
        elif kind in ("unlike", "undislike"):
            prior = signals.get("reaction")
            if prior and (prior[0] > 0) == (kind == "unlike"):
                signals.pop("reaction", None)
        elif kind in ("undo_not_interested", "undo_satisfaction", "unsave"):
            signals.pop({"undo_not_interested": "rejection", "undo_satisfaction": "satisfaction", "unsave": "save"}[kind], None)
        if slot:
            previous = signals.get(slot)
            # Periodic watch updates and repeats do not multiply evidence.
            if slot == "watch" and previous:
                continue
            signals[slot] = (weight, at, index)

    short, long = defaultdict(float), defaultdict(float)
    for row in rows.values():
        terms, signals = row["terms"], row["signals"]
        if not terms:
            continue
        explicit_negative = any(signals.get(slot, (0,))[0] < 0
                                for slot in ("reaction", "satisfaction", "rejection"))
        scale = (1. if row["same"] else .25) / math.sqrt(len(terms))
        for slot, (weight, at, _) in signals.items():
            # Leaving a substantially watched item is not an early skip.
            if slot == "skip" and "watch" in signals:
                continue
            if explicit_negative and weight > 0:
                continue
            # Unknown timestamps do not masquerade as fresh session evidence.
            recent = decay(at, now, RECENT) if at is not None else 0.
            enduring = decay(at, now, 30 * DAY)
            for term in terms:
                short[term] += weight * recent * scale
                long[term] += weight * enduring * scale
    return short, long


def score(item, interests, tokenize):
    terms = set(tokenize(item.get("title"))) 
    if not terms:
        return 0.
    recent, enduring = interests
    # Saturation avoids allowing one heavily viewed topic to overwhelm diversity.
    total = sum(.65 * math.tanh(recent.get(term, 0.) / 3.) +
                .35 * math.tanh(enduring.get(term, 0.) / 5.) for term in terms)
    return max(-1., min(1., total / math.sqrt(len(terms))))
