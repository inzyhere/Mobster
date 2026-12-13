"""Local topic suggestions and topic-feed relevance; never emit private titles."""
import math
import time
import temporal_interests
from collections import Counter
from recommendation_engine import _tokens, _safe_float

# Public semantic vocabulary, not permanent UI categories. Each label is also
# a provider search keyword. Specific topics precede their broader alternatives.
TOPICS = {
    "Android development": ("android development", "kotlin", "jetpack compose", "android studio"),
    "Web development": ("web development", "javascript", "typescript", "reactjs", "html", "css"),
    "Artificial intelligence": ("artificial intelligence", "machine learning", "chatgpt", "llm", "ai"),
    "Filmmaking": ("filmmaking", "cinematography", "film making", "film editing", "screenwriting"),
    "Acting": ("acting", "actor", "audition", "monologue"),
    "Indian cinema": ("indian cinema", "bollywood", "tollywood", "hindi movie"),
    "Asian music": ("asian music", "kpop", "jpop", "k pop", "j pop"),
    "Indian music": ("indian music", "hindi songs", "bollywood songs", "ghazal", "qawwali"),
    "Pop music": ("pop music", "pop songs", "pop hits"),
    "Hip hop": ("hip hop", "rap music", "rapper"),
    "Indian cuisine": ("indian cuisine", "indian food", "biryani", "dosa", "paneer", "dal"),
    "Cooking recipes": ("cooking recipes", "recipe", "recipes", "cooking"),
    "Visual arts": ("visual arts", "painting", "drawing", "illustration", "sketching"),
    "Photography": ("photography", "photographer", "photo editing"),
    "Cricket": ("cricket", "ipl", "test match"),
    "Football": ("football", "soccer", "premier league"),
    "Gaming": ("gaming", "gameplay", "esports", "minecraft"),
    "Comedy": ("comedy", "stand up", "funny", "sketch comedy"),
    "Space": ("space", "astronomy", "nasa", "planet", "galaxy"),
    "Science": ("science", "physics", "chemistry", "biology"),
    "Fitness": ("fitness", "gym", "workout", "exercise"),
    "Travel": ("travel", "travel vlog", "tourism", "destination"),
    "Business": ("business", "startup", "entrepreneurship", "marketing"),
    "History": ("history", "historical", "ancient"),
    "Animation": ("animation", "animated", "anime"),
    "Animals": ("animals", "wildlife", "pets", "cats", "dogs"),
    "Fashion": ("fashion", "outfit", "style"),
    "Automotive": ("automotive", "cars", "motorcycle", "car review"),
    "Documentaries": ("documentary", "documentaries"),
    "Education": ("education", "tutorial", "learning", "lesson"),
    "Technology": ("technology", "tech", "gadgets", "software", "programming", "coding"),
    "Movies": ("movies", "movie", "film", "cinema", "movie trailer"),
    "Music": ("music", "song", "songs", "concert", "music video"),
    "Sports": ("sports", "sport", "athletics"),
    "Food": ("food", "cuisine", "cooking"),
    "Dance": ("dance", "dancing", "choreography"),
    "News": ("news", "current affairs"),
}
DEFAULTS = ("Music", "Comedy", "Technology", "Sports", "Movies", "Travel", "Cooking recipes", "Gaming")
_ALIASES = {label: [set(_tokens(term)) for term in (label,) + terms]
            for label, terms in TOPICS.items()}
_LOOKUP = {label.casefold(): label for label in TOPICS}


def _match(text):
    words = set(_tokens(text))
    return [label for label, aliases in _ALIASES.items()
            if any(alias and alias <= words for alias in aliases)]


def canonical_topic(value):
    return _LOOKUP.get(str(value or "").strip().casefold())


def matches_topic(row, topic):
    label = canonical_topic(topic)
    if not label:
        return False
    text = " ".join(str(row.get(field) or "") for field in
                    ("title", "category", "topic", "tags", "description"))
    return label in _match(text)


def interest_topics(profile, candidates=(), limit=8, surface='home', now=None):
    profile = profile if isinstance(profile, dict) else {}
    strength = _safe_float(profile.get("personalization_strength", .65), .65)
    limit = max(1, min(int(limit), 10))
    scores = Counter()
    now = time.time() if now is None else now
    if strength > 0:
        events = profile.get("feedback_events") or []
        events = events[-500:] if isinstance(events, list) else []
        signals = {}
        weights = {"like": 5, "save": 4, "watch_complete": 4, "replay": 3,
                   "dislike": -5, "not_interested": -7, "swipe_away": -1}
        undo = {"unlike": "like", "unsave": "save", "undislike": "dislike",
                "undo_not_interested": "not_interested"}
        for index, event in enumerate(events):
            if not isinstance(event, dict) or event.get("surface", "home") not in ("home", "videos", "shorts"):
                continue
            url, kind = event.get("url"), event.get("type")
            if not isinstance(url, str) or not url:
                continue
            if kind in undo:
                signals.pop((url, undo[kind]), None)
                continue
            weight = weights.get(kind, 0)
            if kind == "watch_duration":
                watched = _safe_float(event.get("value"))
                duration = _safe_float(event.get("duration"))
                weight = 3 if watched >= 20 or (duration > 0 and watched >= duration * .5) else 0
            if weight:
                labels = _match(str(event.get("title", "")) + " " + str(event.get("topic", "")))
                event_surface = event.get('surface', 'home')
                same_surface = event_surface == surface or (surface == 'home' and event_surface == 'videos')
                stamp = temporal_interests.timestamp(event.get("at"), now)
                signals[(url, kind)] = (weight * (1.0 if same_surface else .35), index, labels, stamp)
        for weight, index, labels, stamp in signals.values():
            # Missing timestamps retain the old bounded order-based heuristic.
            # Dated evidence instead decays with actual elapsed time.
            freshness = (.65 * temporal_interests.decay(stamp, now, temporal_interests.RECENT)
                         + .35 * temporal_interests.decay(stamp, now, 30 * temporal_interests.DAY)
                         if stamp is not None else .4 + .6 * (index + 1) / max(1, len(events)))
            for label in labels:
                scores[label] += weight * freshness / max(1, math.sqrt(len(labels)))
        temporal = temporal_interests.interest_signals(profile, surface, _tokens, now=now)
        # The same reversible short/long-term signals also influence labels.
        # A modest residual preserves cold-start behavior.
        for label, aliases in TOPICS.items():
            texts = (label,) + aliases
            values = [temporal_interests.score({"title": text}, temporal, _tokens) for text in texts]
            strongest = max(values, key=abs, default=0.)
            scores[label] += 2.0 * strongest
        affinity = profile.get("topic_affinity") or {}
        if isinstance(affinity, dict):
            for text, value in affinity.items():
                for label in _match(text):
                    scores[label] += max(-4, min(4, _safe_float(value)))
    # Current public candidates provide cold-start context, not user history.
    supply = Counter()
    for row in list(candidates)[:60]:
        if isinstance(row, dict):
            for label in _match(str(row.get("title", "")) + " " + str(row.get("category", ""))):
                supply[label] += 1
    learned = sorted((label for label in scores if scores[label] > 0),
                     key=lambda label: (-scores[label], -supply[label], label))
    exploration = sorted((label for label in supply if scores[label] >= 0),
                         key=lambda label: (-supply[label], label))
    result = list(dict.fromkeys(learned + exploration +
                                [label for label in DEFAULTS if scores[label] >= 0]))
    return result[:limit]
