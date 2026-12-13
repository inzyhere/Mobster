"""Bounded local/session sequence model based on qualified media consumption.

Learn directed token transitions from timestamped, distinct items on the same
surface. This is a smoothed first-order Markov heuristic, not a neural
sequence model. It creates no new telemetry or persistent user identifiers.
"""
import math
import time
from collections import defaultdict
try:
    from .temporal_interests import timestamp
except ImportError:
    from temporal_interests import timestamp

MAX_EVENTS = 500
MAX_TERMS = 8
MAX_ITEMS = 80
SESSION_GAP = 30 * 60
HALF_LIFE = 7 * 86400
MAX_BONUS = .7


def _terms(item, tokenize):
    return tuple(dict.fromkeys(tokenize(item.get("title"))))[:MAX_TERMS]


def _number(value):
    try:
        number = float(value)
        return number if math.isfinite(number) else 0.
    except (ValueError, TypeError, OverflowError):
        return 0.


def build(profile, surface, tokenize, *, now=None):
    now = time.time() if now is None else now
    # Keep one qualified consumption per item. An explicit negative preference
    # removes the item from the positive sequence; undo restores its eligibility.
    items = {}
    for index, event in enumerate((profile.get("feedback_events") or [])[-MAX_EVENTS:]):
        if not isinstance(event, dict) or (event.get("surface") or "home") != surface:
            continue
        url = event.get("url")
        stamp = timestamp(event.get("at"), now)
        if not isinstance(url, str) or not url or stamp is None:
            continue
        row = items.setdefault(url, {"terms": (), "at": None, "order": index,
                                     "reaction": None, "rejected": False, "satisfaction": None})
        if event.get("title"):
            row["terms"] = _terms(event, tokenize)
        kind = event.get("type")
        if kind in ("like", "dislike"):
            row["reaction"] = kind
        elif kind in ("unlike", "undislike") and row["reaction"] == kind[2:]:
            row["reaction"] = None
        elif kind == "not_interested":
            row["rejected"] = True
        elif kind == "undo_not_interested":
            row["rejected"] = False
        elif kind in ("satisfied", "not_satisfied"):
            row["satisfaction"] = kind
        elif kind == "undo_satisfaction":
            row["satisfaction"] = None
        watched, duration = _number(event.get("value")), _number(event.get("duration"))
        qualified = kind in ("watch_complete", "replay") or (
            kind == "watch_duration" and (watched >= 20 or
            (duration > 0 and watched >= 5 and watched >= .5 * duration)))
        if qualified and row["at"] is None:
            # First qualified timestamp: progress checkpoints cannot move a
            # previously consumed item to the end of the current session.
            row["at"], row["order"] = stamp, index

    history = sorted((row for row in items.values() if row["at"] is not None),
                     key=lambda row: (row["at"], row["order"]))[-MAX_ITEMS:]
    transitions = defaultdict(lambda: defaultdict(float))
    totals = defaultdict(float)
    previous = None
    for row in history:
        if (row["rejected"] or row["reaction"] == "dislike" or
                row["satisfaction"] == "not_satisfied" or not row["terms"]):
            previous = None
            continue
        if previous and 0 <= row["at"] - previous["at"] <= SESSION_GAP:
            weight = 2. ** (-max(0., now - row["at"]) / HALF_LIFE)
            for source in previous["terms"]:
                for target in row["terms"]:
                    if source == target:
                        continue
                    evidence = weight / len(row["terms"])
                    transitions[source][target] += evidence
                    totals[source] += evidence
        previous = row

    # Never extrapolate a prior session into a new one.
    anchor = previous["terms"] if previous and now - previous["at"] <= SESSION_GAP else ()
    return anchor, {key: dict(values) for key, values in transitions.items()}, dict(totals)


def score(item, model, tokenize):
    anchor, transitions, totals = model
    terms = _terms(item, tokenize)
    if not anchor or not terms:
        return 0.
    scores = []
    for source in anchor:
        evidence = sum(transitions.get(source, {}).get(target, 0.) for target in terms)
        # Prior mass shrinks low-support transitions toward no bonus.
        scores.append(evidence / (totals.get(source, 0.) + 3.))
    return min(MAX_BONUS, max(0., sum(scores) / len(scores)))
