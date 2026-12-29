"""Public search discovery. Results are hints, never playback grants."""
from collections import Counter
from dataclasses import dataclass
from typing import Callable, Iterable
import json
import logging
import os
import re
import unicodedata
from urllib.parse import urlencode, urlsplit
from urllib.request import Request, build_opener

from .video_provider_discovery import NoRedirect
from .video_search import peertube_page, archive_page, tokens, _EPISODE, row, topic_query, identity
from .video_watch import landing_target, target
from .video_discovery_urls import discovery_link_url

# Only submitted bounded search phrases may reach discovery providers.
# Never attach account IDs, location, authorization headers or history.
# Block explicit private markers and unrelated numeric identifiers.
_PRIVATE_MARKER = (
    r'(?:my|mine|me|our|password|passcode|token|secret|address|email|phone|private|'
    r'login|patient|diagnosis|medical|bank|account|suicide|pregnant|hiv|cancer|porn|sex|'
    r'depression|anxiety|therapy|prescription|disease|symptoms|pregnancy|abortion|'
    r'addiction|assault|abuse|passport|ssn|otp|pin|key|wallet|address|family|'
    r'मेरा|मेरी|पासवर्ड|میرا|پاسورڈ)')
# Keep every existing boundary check. Also match whole whitespace-delimited
# tokens, since a final Devanagari vowel sign is not a Python word character.
# Check both edges together so a name ending in the same letters still works.
_PRIVATE = re.compile(rf'\b{_PRIVATE_MARKER}\b|(?<!\S){_PRIVATE_MARKER}(?!\S)', re.I)
_SEASON = re.compile(r'\b(?:season|series)\s+0*\d{1,3}\b', re.I)
_WEAK = {'season', 'episode', 'movie', 'series', 'interviews', 'interview',
         'tutorial', 'tutorials', 'highlights', 'music', 'official', 'live', 'songs'}
_MEDIA_CONTEXT = _WEAK | {
    'trailer', 'teaser', 'gameplay', 'review', 'reviews', 'unboxing', 'comparison',
    'walkthrough', 'stream', 'part', 'film', 'demo', 'ट्रेलर', 'फिल्म', 'समीक्षा',
    'वीडियो', 'एपिसोड', 'भाग', 'جائزہ', 'فلم',
}
_MEDIA_FORMAT = re.compile(r'(?:(?:2|4|8|16)k|[234]d|(?:360|480|720|1080|1440|2160|4320)p)')
_FILM_FORMAT = re.compile(r'(?:8|16|35|65|70)mm')
_FILM_CUES = frozenset({'footage','film','camera','lens','projector','cinema','macro'})
_PRIVATE_LOCATION = re.compile(r'\b(?:(?:near|around|close to)\s+(?:me|my|mine|our|home|house|flat|office|workplace|current location)|(?:mera|meri|mere)\s+(?:ghar|makan|address|office|number))\b',re.I)
_HINGLISH_CUES = frozenset({'subah','shaam','dhund','raat','kaise','kyu','kyun','ka','ki','ke','ko',
                           'mein','hai','hain','nahi','nahin','wala','wali','karke',
                           'karen','karna','karo','dala','milra','milta','hota','hoti','se','par','tak','kyunki'})
_IDENTIFIER_CONTEXT = {'id','uid','user','username','code','card','number','room','unit',
                       'street','house','flat','zip','postal','mobile','contact','pass'}


def _numbered_media(parts):
    """Recognize a single media notation without admitting general numeric IDs."""
    numbered = [part for part in parts if any(c.isdecimal() for c in part)]
    if len(numbered) != 1 or len(parts) < 2:
        return False
    term = numbered[0]
    words = set(parts) - {term}
    if words & _IDENTIFIER_CONTEXT or not any(tokens(word) for word in words):
        return False
    if _MEDIA_FORMAT.fullmatch(term):
        return True
    if _FILM_FORMAT.fullmatch(term) and words & _FILM_CUES:
        return True
    # A standalone sequel number after a title, or a short model number
    # with a media cue. Preserve it for the literal numbered ranker.
    if re.fullmatch(r'[1-9][0-9]?', term):
        sequel = len(parts) == 2 and len(term) == 1 and parts[-1] == term
        return sequel or (bool(words & _MEDIA_CONTEXT) and len(parts) >= 3)
    # Compact labels such as F1 and PS5 require a second, media-specific
    # word. Check the stem separately so digits cannot mask a private term.
    code = re.fullmatch(r'([a-z]{1,3})[1-9]', term)
    return bool(code and words & _MEDIA_CONTEXT and code[1] not in _IDENTIFIER_CONTEXT
                and not _PRIVATE.search(code[1]))


def _public_projection(query):
    """Normalize ordinary search language without exposing private identifiers.

    A submitted public landmark or physical relation such as "near the
    horizon" is not an attached location. Preserve explicit personal
    proximity, identifiers, URLs, and all other existing private markers.
    A romanized Hindi locative me is removed only in clearly mixed-language
    context, never from a private location expression or English-only query.
    """
    text=' '.join(unicodedata.normalize('NFKC',query).casefold().split())
    if len(text)>100 or _PRIVATE_LOCATION.search(text):
        return None
    # Punctuation for a natural-language question is not an identifier.
    # Keep dots, @, slashes, numeric delimiters and other symbols for the
    # existing deny checks rather than normalizing them into acceptable text.
    text=re.sub(r'[!?]+$', '', text).rstrip()
    words=set(text.split())
    if 'me' in words and len(words & _HINGLISH_CUES)>=2:
        text=re.sub(r'(?<!\S)me(?!\S)', ' ',text)
        text=' '.join(text.split())
    return text if text and not _PRIVATE.search(text) else None


def public_words(query):
    text = _public_projection(query)
    if not text:
        return None
    title = _SEASON.sub(' ', _EPISODE.sub(' ', text))
    # Validate word-internal punctuation only. URLs, addresses and handles
    # remain local. lookup_phrase sends the original normalized title.
    checked = re.sub(r"(?<=[^\W\d_])[-'’](?=[^\W\d_])", ' ', title)
    if checked != title and (_PRIVATE.search(checked) or _PRIVATE_LOCATION.search(checked)):
        return None
    if any(c != ' ' and unicodedata.category(c)[0] not in 'LM' and not c.isdecimal()
           for c in checked):
        return None
    if any(c.isdecimal() for c in checked):
        if title != text or not _numbered_media(checked.split()):
            return None
    words = tokens(title)
    if not 1 <= len(words) <= 18:
        return None
    return words


def keyword(query):
    words = public_words(query)
    if not words:
        return None
    from wordfreq import get_frequency_dict
    choices = []
    for word in words:
        cjk = '\u3040' <= word[0] <= '\u30ff' or '\u4e00' <= word[0] <= '\u9fff'
        if not (2 if cjk else 3) <= len(word) <= 20:
            continue
        language = ('ja' if cjk else 'hi' if '\u0900' <= word[0] <= '\u097f' else
                    'ur' if '\u0600' <= word[0] <= '\u06ff' else
                    'ru' if '\u0400' <= word[0] <= '\u04ff' else 'en')
        frequency = get_frequency_dict(language, 'small').get(word)
        if frequency:
            choices.append((word in _WEAK, frequency, word))
    return min(choices)[2] if choices else None


def lookup_phrase(query):
    """Submitted search intent only; never account context or private identifiers.

    Keep complete entity names and structured season/episode identifiers.
    External providers receive this bounded phrase, not search history.
    """
    normalized = _public_projection(query)
    if not normalized or not public_words(normalized):
        return None
    return normalized


@dataclass(frozen=True)
class Provider:
    name: str
    lookup: Callable[[str], Iterable[dict]]
    interval: int
    # Generic independent web indices supply hints for any public publisher.
    web_hints: bool = False
    # Total time for a background lookup, separate from request and pacing limits.
    lookup_seconds: int = 8

    def fetch(self, word):
        """Consume lazy adapters on the lookup thread, keeping same-page alternatives."""
        hits = self.lookup(word)
        from .video_dailymotion import CatalogueBatch
        return hits if isinstance(hits, (WebShortlist, CatalogueBatch)) else list(hits)


def _client():
    return build_opener(NoRedirect())


def _request(url, headers, body=None, *, timeout=3):
    request = Request(url, headers={'Accept': 'application/json', **headers}, data=body)
    with _client().open(request, timeout=timeout) as response:
        raw = response.read(524289)
    if len(raw) > 524288:
        raise ValueError('oversized discovery response')
    return json.loads(raw)


def crawlable_hint(hit):
    """Opaque page paths may enter validation, never the serving index."""
    return hit.get('_metadata_evidence') is True or hit.get('_web_page_hint') is True


def _hints(items, field, *, structured_video=False, public_web_pages=False, submitted=None):
    if not isinstance(items, list) or len(items)>20:
        raise ValueError('invalid discovery response')
    terms = set(tokens(topic_query(submitted))) if submitted else set()

    def prioritize(hit, item):
        # Reduce the already returned public snippet to a temporary count.
        # Never retain the snippet, put it in hint_terms or pass it off as
        # publisher metadata. No extra requests or outbound query expansion.
        if not terms:
            return hit
        words = set(tokens(hit['title']))
        if not terms.intersection(words):
            return hit
        for field_name in ('description','snippet','content'):
            value = item.get(field_name)
            if isinstance(value, str) and value:
                covered = terms.intersection(words.union(tokens(value[:512])))
                if covered - words:
                    hit['_hint_coverage'] = len(covered)
                break
        return hit
    for item in items:
        if not isinstance(item, dict):
            continue
        raw = item.get(field)
        url = discovery_link_url(raw)
        # A structured Google result can point to a publisher's real video
        # page without a conventional /watch or /video path. This remains a
        # weak discovery hint; publisher-side primary evidence is required.
        pagemap = item.get('pagemap') if structured_video else None
        objects = pagemap.get('videoobject') if isinstance(pagemap, dict) else None
        evidence = isinstance(objects, list) and any(
            isinstance(obj, dict) and isinstance(obj.get('name'), str)
            and obj['name'].strip() and any(
                isinstance(obj.get(k), str) and obj[k].strip()
                for k in ('thumbnailurl', 'embedurl', 'contenturl', 'duration'))
            for obj in objects[:20])
        if not target(url, metadata_evidence=evidence or public_web_pages):
            # General web results may include an article/directory containing
            # useful outbound video-page evidence. Keep a distinct hint type;
            # never pass it through the serving-video row constructor.
            if (public_web_pages or evidence) and landing_target(url):
                title=item.get('title')
                if isinstance(title,str) and title.strip():
                    yield prioritize({'url':url,'domain':urlsplit(url).hostname,'title':title.strip()[:300],
                           'content_type':'discovery_only','_landing_page_hint':True}, item)
            continue
        hit = row(item.get('title'), url, provider='candidate')
        if hit:
            if evidence:
                hit['_metadata_evidence'] = True
            elif public_web_pages and not target(url):
                hit['_web_page_hint'] = True
            yield prioritize(hit, item)


def google(word, *, public_metadata=False):
    # Programmable Search is web, not a Google Videos API. Restrict results
    # to structured video hints and check the original publisher independently.
    params = urlencode({'q': word+' more:pagemap:videoobject', 'safe': 'off' if public_metadata else 'active',
                        'cx': os.environ['MOBSTER_GOOGLE_CX'], 'num': 10})
    data = _request('https://customsearch.googleapis.com/customsearch/v1?'+params,
                    {'X-Goog-Api-Key': os.environ['MOBSTER_GOOGLE_SEARCH_KEY']})
    return _hints(data.get('items', []), 'link', structured_video=True, submitted=word)


def brave(word, *, public_metadata=False):
    params = urlencode({'q': word, 'safesearch': 'off' if public_metadata else 'strict', 'count': 12})
    data = _request('https://api.search.brave.com/res/v1/videos/search?'+params,
                    {'X-Subscription-Token': os.environ['MOBSTER_BRAVE_SEARCH_KEY']})
    return _hints(data['results'], 'url', submitted=word)


def firecrawl(word, *, video_paths=False):
    """Anonymous official web search API: URL hints only, never scrape.

    Deliberately send no authentication or billing account credentials.
    Daily per-IP free caps and Retry-After are honored; no quota workaround.
    """
    suffix = ' inurl:video' if video_paths else ' video'
    params = {'query':word+suffix,'limit':20,
              'sources':[{'type':'web'}],'safe':False,'timeout':5000}
    body = json.dumps(params).encode()
    data = _request('https://api.firecrawl.dev/v2/search',
                    {'Content-Type':'application/json'}, body, timeout=7)
    if data.get('success') is not True or not isinstance(data.get('data'), dict):
        raise ValueError('invalid web discovery response')
    # Use a single result page. Share the direct-publisher reservation
    # and initial 12-identity batch with the other anonymous web input.
    return _web_shortlist(data['data'].get('web', []), word)


class WebShortlist(list):
    """Only the original shortlist is iterable. Alternatives expire with this lookup."""
    def __init__(self, selected, backups):
        super().__init__(selected.values())
        remaining = {}
        for hit in backups:
            key = identity(hit['url'])
            if key not in selected:
                remaining.setdefault(key, hit)
        self.alternatives = tuple(remaining.values())


# Ordering cues only. Pages without these words stay eligible. Never treat
# a URL, a profile or a search engine title as publisher video evidence.
_MEDIA_WORDS = frozenset({
    'video','videos','watch','clip','clips','interview','interviews','livestream',
    'podcast','podcasts','episode','episodes','vlog','trailer','replay','webinar',
    'highlights','gameplay','shorts','reel','concert','vídeo','vídeos','vidéo',
    'वीडियो','व्हिडिओ','मुलाखत','ویڈیو','видео','動画','视频',
})


def media_priority(hit, terms):
    title = set(tokens(hit['title']))
    path = set(tokens(urlsplit(hit['url']).path.replace('-', ' ').replace('_',' ')))
    combined = title | path
    if not terms or not terms.issubset(combined):
        return 0
    return len(((title | (path - {'watch','video'})) - terms) & _MEDIA_WORDS)


def _web_shortlist(items, word, *, page_limit=40):
    """Look past high-ranking directories without growing the validation queue."""
    if not isinstance(items, list) or len(items) > page_limit:
        raise ValueError('invalid independent web response')
    # Reuse the provider-independent parser and its per-batch size bound.
    rows = [hit for start in range(0, len(items), 20)
            for hit in _hints(items[start:start+20], 'url', public_web_pages=True, submitted=word)]
    terms = set(tokens(topic_query(word)))
    candidates = {}
    for hit in rows:
        if not target(hit['url']):
            continue
        matched = len(terms.intersection(tokens(hit['title'])))
        if not matched or matched*2 < len(terms):
            continue
        host = hit['domain'].removeprefix('www.')
        if host not in candidates or matched > candidates[host][0]:
            candidates[host] = (matched, hit)
    # Give direct publishers the first turns. Keep web order for other
    # equally supported leads. Only the normal ranker scores results.
    direct = sorted(candidates.values(), key=lambda pair: -pair[0])[:3]
    # Another interview from the same publisher or a programme page with an
    # embedded film may be far behind equally named directory entries.
    # Reserve a few turns for these, preserving every other lead for refill.
    contextual = [(r, media_priority(r,terms)) for r in rows]
    contextual = [r for r, score in sorted(contextual, key=lambda x:
                  (not target(x[0]['url']), -x[1])) if score]
    direct_rows = [h for _,h in direct]
    direct_keys = {identity(h['url']) for h in direct_rows}
    extra = [r for r in contextual if identity(r['url']) not in direct_keys]
    selected = {}
    for hit in direct_rows + extra[:4] + rows:
        selected.setdefault(identity(hit['url']), hit)
        if len(selected) == 12:
            break
    # A dominant first page can hide independent programme pages or
    # articles with video links. Use only the same response and replace
    # at most three entries from the tail. Prefer full title matches
    # before support from the temporary snippet coverage count.
    if len(selected)==12 and terms:
        hosts = Counter(r['domain'].removeprefix('www.') for r in selected.values())
        def complete(hit):
            return terms.issubset(tokens(hit['title'])) or hit.get('_hint_coverage') == len(terms)

        backups = [r for r in rows if
                   (target(r['url']) or r.get('_web_page_hint') or r.get('_landing_page_hint'))
                   and complete(r)]
        protected = direct_keys | {identity(r['url']) for r in extra[:4]}
        replacements = 0
        # A direct watch page beyond the three initial reservations can
        # still improve publisher breadth without growing the frontier.
        # Prefer full title matches, then direct paths, then discovery-only
        # pages. No candidate is granted serving eligibility here.
        backups.sort(key=lambda r:(
            not terms.issubset(tokens(r['title'])), not target(r['url'])))
        for alternate in backups:
            host = alternate['domain'].removeprefix('www.')
            candidate = identity(alternate['url'])
            if host in hosts or candidate in selected:
                continue
            key = next((key for key in reversed(selected)
                        if hosts[selected[key]['domain'].removeprefix('www.')]>1
                        and (target(alternate['url']) or key not in protected)),None)
            if key is None:
                # Twelve different directories can still miss the subject.
                # Only a direct watch link with full title evidence can take
                # a sole slot from an incomplete, indirect result.
                if not target(alternate['url']) or not terms.issubset(tokens(alternate['title'])):
                    continue
                key = next((key for key in reversed(selected)
                            if not target(selected[key]['url']) and not complete(selected[key])), None)
                if key is None:
                    break
            hosts[selected.pop(key)['domain'].removeprefix('www.')] -= 1
            hosts[host] = 1
            selected[candidate] = alternate
            replacements += 1
            if replacements==3:
                break
        return WebShortlist(selected, [*extra, *backups])
    return list(selected.values())


def freeserp(word):
    """Independent keyless full-web index. Only URLs/titles as crawl hints.

    The documented endpoint invites programmatic use without accounts or
    billing. Identify the application and use the shared provider budget.
    Never request the site's cached full text, profile summaries, or scores.
    """
    # Search the documented first-page pool in one request. The existing
    # byte ceiling and shared validation budget stay fixed.
    page_limit=100
    params = urlencode({'index': 'web', 'q': word+' video', 'size': page_limit})
    data = _request('https://freeserp.ai/api.php?'+params,
                    {'User-Agent':'MobsterVideoBot/1.0',
                     'X-Agent':'MobsterVideoBot/1.0'}, timeout=10)
    if isinstance(data, dict) and data.get('engine_fallback'):
        raise ValueError('profile fallback')
    if (not isinstance(data, dict) or data.get('ok') is not True or
            data.get('index') != 'web'):
        raise ValueError('independent web index unavailable')
    # The service may silently fall back to a homepage-profile index.
    # Never interpret its profiles or page snippets as actual video evidence.
    if 'results' not in data:
        raise ValueError('invalid independent web response')
    return _web_shortlist(data['results'], word, page_limit=page_limit)


def tavily_key():
    # Reuse the deployed server-side variable. Reject ambiguous dual
    # configuration rather than silently selecting a different billing account.
    existing = os.getenv('MOBSTER_TAVILY_API_KEY', '').strip()
    alternate = os.getenv('MOBSTER_TAVILY_KEY', '').strip()
    if existing and alternate and existing != alternate:
        return None
    return existing or alternate or None


def tavily_credit_state(usage):
    """A non-sensitive reason code; never log usage bodies or keys."""
    if not isinstance(usage, dict):
        return 'response_shape'
    account, key = usage.get('account'), usage.get('key')
    if not isinstance(account, dict) or not isinstance(key, dict):
        return 'account_key_shape'
    plan = account.get('current_plan')
    if not isinstance(plan, str) or plan.strip().casefold() not in ('researcher', 'free', 'researcher (free)'):
        return 'free_plan_unverified'
    used, limit = account.get('plan_usage'), account.get('plan_limit')
    paid, paid_limit = account.get('paygo_usage'), account.get('paygo_limit')
    if not all(type(v) is int for v in (used, limit)):
        return 'plan_allowance_unverified'
    if not all(type(v) is int for v in (paid, paid_limit)) or paid != 0 or paid_limit != 0:
        return 'paygo_zero_unverified'
    if not (0 <= used < limit - 1 and 0 < limit <= 1000):
        return 'free_allowance_unavailable'
    key_used, key_limit = key.get('usage'), key.get('limit')
    if type(key_used) is not int or key_used < 0 or 'limit' not in key:
        return 'key_allowance_unverified'
    if not (key_limit is None or (type(key_limit) is int and key_used < key_limit)):
        return 'key_allowance_unavailable'
    return 'verified_free'


def tavily_free_credit_available(usage):
    """Require a known free plan, positive remaining credits, and no paid allowance."""
    return tavily_credit_state(usage) == 'verified_free'


def tavily(word):
    key = tavily_key()
    if not key:
        raise ValueError('Tavily credential unavailable or ambiguous')
    headers = {'Authorization': 'Bearer '+key}
    state=tavily_credit_state(_request('https://api.tavily.com/usage', headers))
    if state != 'verified_free':
        logging.getLogger('gunicorn.error').info('Tavily free-credit guard=%s',state)
        raise ValueError('Tavily free-credit or spending status unverified')
    body = json.dumps({'query': word+' video', 'max_results': 10, 'search_depth': 'basic',
                       'auto_parameters': False, 'include_answer': False,
                       'include_raw_content': False}).encode()
    data = _request('https://api.tavily.com/search',
                    {'Authorization': 'Bearer '+key,
                     'Content-Type': 'application/json'}, body)
    return _hints(data['results'], 'url', public_web_pages=True, submitted=word)


def providers(*, video_paths=False, public_index=False):
    # Key presence alone is never authorization to use credits or retain URLs.
    from functools import partial
    from . import video_metasearch
    grants = set(os.getenv('MOBSTER_FREE_URL_DISCOVERY', '').split(','))
    public = public_index and os.getenv('MOBSTER_WEB_STRICT_ADMISSION', 'false').lower() != 'true'
    direct = (public and 'searxng' in grants and
              os.getenv('MOBSTER_DAILYMOTION_DIRECT_ENABLED', 'false').lower() == 'true')
    if direct:
        # The existing metasearch queried Dailymotion and Sepia together.
        # Replace it with those same publisher endpoints, not duplicate calls.
        from .video_dailymotion import search as dailymotion_search
        yield Provider('dailymotion', dailymotion_search, 8, lookup_seconds=11)
    if public and 'searxng' in grants and video_metasearch.installed() and not direct:
        # SearXNG already searches Sepia. Never send a second copy of the phrase.
        yield Provider('searxng', video_metasearch.videos, 8, web_hints=True,
                       lookup_seconds=video_metasearch.PROCESS_SECONDS + 1)
    else:
        yield Provider('sepia', lambda w: peertube_page(_client(), w, 0, 20, evidence=True,
                                                        public_metadata=public)[0], 5)
    yield Provider('archive', lambda w: archive_page(_client(), w, 0, 20, discovery_recall=True)[0], 5)
    for name, method, required in (
        ('google', google, ('MOBSTER_GOOGLE_CX', 'MOBSTER_GOOGLE_SEARCH_KEY')),
        ('brave', brave, ('MOBSTER_BRAVE_SEARCH_KEY',)),
    ):
        if name in grants and all(os.getenv(k) for k in required):
            yield Provider(name, partial(method, public_metadata=public), 3600, web_hints=True)
    if public and ('wikimedia' in grants or
                   os.getenv('MOBSTER_WIKIMEDIA_DISCOVERY_ENABLED','false').lower()=='true'):
        from .video_wikimedia import search as commons_search
        yield Provider('wikimedia', commons_search, 15, lookup_seconds=8)
    if 'firecrawl' in grants:
        yield Provider('firecrawl', lambda word: firecrawl(word, video_paths=video_paths), 60, web_hints=True)
    # Explicitly configured existing free account, never keyless fallback
    # or a paid request. tavily() checks free-plan/spending status before
    # every search. Put the hourly lane before the frequently paced one so
    # a saturated local executor does not repeatedly forfeit this turn.
    if ('tavily' in grants or (public and
            os.getenv('MOBSTER_TAVILY_FREE_DISCOVERY_ENABLED','false').lower()=='true')) and tavily_key():
        yield Provider('tavily', tavily, 3600, web_hints=True,lookup_seconds=8)
    if 'freeserp' in grants:
        # Public docs request reasonable traffic (a few calls/second).
        # One global reservation per five seconds is deliberately conservative.
        yield Provider('freeserp', freeserp, 5, web_hints=True, lookup_seconds=12)
