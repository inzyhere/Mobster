"""Bounded, origin-authorized primary watch-page revalidation."""
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timezone
from html.parser import HTMLParser
import json
import logging
import re
import time
from urllib.parse import urljoin, urlsplit

from .video_search import (public_url, identity, video_navigation_url, document_page,
                           duration_seconds, specific_video_metadata)
from .video_discovery_urls import (PLAYER_META_KEYS, declared_player_watch, discovery_link_url,
                                   canonical_public_embed_watch, metadata_only_origin,
                                   resolve_watch_anchor, watch_target as target, plain_page)
from .video_sitemap_crawler import (MAX_ROBOTS, PublisherHTTPError, fetch,
                                    robots_policy, same_origin)


def landing_target(url):
    """A nominated document/directory is discovery-only, never a watch record."""
    if not plain_page(url,root=True) or target(url,metadata_evidence=True):
        return False
    return bool(document_page(url) or video_navigation_url(url) or urlsplit(url).path in ('','/'))


def schema_types(value):
    values = value if isinstance(value, list) else [value]
    result = set()
    for item in values:
        if not isinstance(item, str):
            continue
        for prefix in ('https://schema.org/', 'http://schema.org/', 'schema:'):
            if item.startswith(prefix):
                item = item[len(prefix):]
                break
        result.add(item)
    return result


def same_page_action(value, page):
    """Recognize a single self-link or time offset. Never resolve an action."""
    if isinstance(value, list) and len(value) == 1:
        value = value[0]
    if not isinstance(value, dict) or not isinstance(value.get('@type'), str):
        return False
    kinds = schema_types(value['@type'])
    target_url = value.get('target')
    # Require exact keys. This rejects access specifications, entry points,
    # alternate targets and any other instructions, even on a watch action.
    if kinds == {'WatchAction'}:
        return set(value) == {'@type', 'target'} and target_url == page
    if (kinds != {'SeekToAction'} or set(value) != {'@type', 'target', 'startOffset-input'}
            or value['startOffset-input'] != 'required name=seek_to_second_number'
            or not isinstance(target_url, str)):
        return False
    prefix = page + ('&' if '?' in page else '?')
    return (target_url.startswith(prefix)
            and re.fullmatch(r'[A-Za-z][A-Za-z0-9_-]{0,31}=\{seek_to_second_number\}',
                             target_url[len(prefix):]) is not None)


def video_thumbnail(value, title, url):
    items = value if isinstance(value, list) else [value]
    for item in items[:32]:
        if isinstance(item, dict):
            if 'ImageObject' not in schema_types(item.get('@type')):
                continue
            item = item.get('contentUrl') or item.get('url')
        thumb = public_url(item)
        if thumb and not urlsplit(thumb).query and specific_video_metadata(title, url, thumb):
            return thumb
    return None


@dataclass(frozen=True)
class Observation:
    title: str
    thumbnail: str
    duration: int | None
    rating: str | None
    links: tuple
    published: datetime | None
    open_license: str | None = None
    # Public cross-origin watch links are discovery hints only.
    external_links: tuple = ()
    metadata_endpoint: str | None = None
    description: str | None = None
    # Anchor text may route future validation, never publisher evidence.
    link_titles: tuple = ()


def native_video_source(src, media_type, page):
    """Check source shape only. Never retain, follow or expose the media URL."""
    if not src or len(src) > 2048 or src.strip().startswith(('?', '#')):
        return False
    try:
        url = public_url(urljoin(page,src))
    except ValueError:
        return False
    if not url or url == page:
        return False
    mime = (media_type or '').split(';',1)[0].strip().lower()
    path = urlsplit(url).path.lower()
    if path.endswith(('.mp3','.m4a','.aac','.wav','.oga','.flac','.opus','.jpg','.jpeg','.png','.gif','.webp','.html')):
        return False
    return (mime in {'video/mp4','video/webm','video/ogg','video/quicktime'} if mime
            else path.endswith(('.mp4','.m4v','.webm','.mov','.ogv')))


class WatchPage(HTMLParser):
    CDATA_CONTENT_ELEMENTS = (*HTMLParser.CDATA_CONTENT_ELEMENTS, 'title', 'textarea', 'noscript')

    def __init__(self, url):
        super().__init__()
        self.url = url
        self.videos = []
        self.template_depth = 0
        self.media_context = None
        self.native_count = 0
        self.native_source = False
        self.native_poster = None
        self.canonical = []
        self.in_head = False
        self.head_closed = False
        self.oembed_links = set()
        self.head_players = set()
        self.head_titles = set()
        self.head_descriptions = set()
        self.links = {}
        self.external_links = {}
        self.external_hosts = Counter()
        self.declared_links = {}
        self.anchor = None
        self.jsonld = False
        self.denied = False
        self.hard_denied = False
        self.opted_out = False
        self.access_restricted = False
        self.primary = False
        self.og_types = set()
        self.webpages = []
        self.graph = {}

    def note_public_embed(self, raw, title=''):
        # Explicit player declarations are nomination evidence only. Never
        # put the original iframe/player URL on the network frontier.
        if not isinstance(raw, str) or len(raw) > 2048 or len(self.declared_links) >= 8:
            return
        try:
            watch = canonical_public_embed_watch(urljoin(self.url, raw))
        except ValueError:
            return
        if watch and watch != self.url and target(watch):
            self.declared_links.setdefault(watch, title[:300] if isinstance(title, str) else '')

    def note_external_anchor(self, link, title):
        # Keep the first link for each publisher. A repeated navigation
        # menu can otherwise consume every slot before the topic is known.
        if link not in self.external_links:
            host = urlsplit(link).hostname.removeprefix('www.')
            if len(self.external_links) >= 8:
                if host in self.external_hosts or len(self.external_hosts) == 8:
                    return
                for previous in reversed(self.external_links):
                    other = urlsplit(previous).hostname.removeprefix('www.')
                    if self.external_hosts[other] > 1:
                        self.external_hosts[other] -= 1
                        del self.external_links[previous]
                        break
            self.external_links[link] = title[:300]
            self.external_hosts[host] += 1
        elif not self.external_links[link].strip():
            self.external_links[link] = title[:300]
        self.anchor = link

    def handle_starttag(self, name, attrs):
        if name == 'template':
            self.template_depth += 1
        if self.template_depth:
            return
        a = dict(attrs)
        if name in ('video','audio','picture'):
            self.media_context = name
        if name == 'video':
            self.native_count += 1
            poster = a.get('poster') or ''
            if poster and len(poster) <= 2048:
                try:
                    self.native_poster = urljoin(self.url, poster)
                except ValueError:
                    self.native_poster = None
        if name in ('video','source') and self.media_context == 'video' and self.native_count == 1:
            self.native_source |= native_video_source(a.get('src'), a.get('type'), self.url)
        rel = (a.get('rel') or '').lower().split()
        if name == 'head' and not self.head_closed:
            self.in_head = True
        if name == 'body':
            self.in_head = False
            self.head_closed = True
        if (name == 'link' and self.in_head and 'alternate' in rel and 'nofollow' not in rel
                and (a.get('type') or '').lower() == 'application/json+oembed'
                and len(self.oembed_links) < 2):
            href = a.get('href') or ''
            self.oembed_links.add(href if len(href) <= 2048 else '')
        if name == 'link' and 'canonical' in rel:
            href = a.get('href')
            self.canonical.append(urljoin(self.url, href) if href else None)
        if name == 'meta':
            key = (a.get('name') or a.get('property') or '').strip().lower()
            value = (a.get('content') or '').lower()
            if self.in_head and key in ('og:title', 'twitter:title', 'og:description', 'twitter:description'):
                bucket = self.head_titles if key.endswith(':title') else self.head_descriptions
                if len(bucket) < 2:
                    text = a.get('content') or ''
                    bucket.add(text if len(text) <= 1024 else None)
            if self.in_head and key in PLAYER_META_KEYS and len(self.head_players) <= 8:
                player = a.get('content') or ''
                self.head_players.add(player if len(player) <= 2048 else '')
            if key in ('og:title', 'og:image', 'og:image:secure_url', 'og:video',
                       'og:video:url', 'og:video:secure_url', 'og:url', 'video:duration',
                       'og:description'):
                self.graph.setdefault(key, set()).add(a.get('content') or '')
            if key in ('robots', 'mobsterbot', 'mobstervideobot') and re.search(
                    r'\b(noindex|none|nofollow|noarchive|nosnippet|noimageindex)\b', value):
                self.denied = True
                self.hard_denied = True
                self.opted_out = True
            if key == 'og:type':
                self.og_types.add(value)
                if value in ('video', 'video.movie', 'video.episode', 'video.tv_show', 'video.other'):
                    self.primary = True
                else:
                    self.denied = True
                    # A generic site type is not affirmative article evidence;
                    # only an explicit schema mainEntity may disambiguate it.
                    if value not in ('','website'):
                        self.hard_denied = True
        if name in ('script', 'style'):
            self.anchor = None
        if name == 'a':
            self.anchor = None
            link = resolve_watch_anchor(self.url, a.get('href'))
            if not link:
                return
            # Use the same narrow canonical public video identity as the
            # discovery adapters, stripping only recognized tracking fields.
            link = discovery_link_url(link)
            if 'nofollow' not in rel and link != self.url and target(link):
                if same_origin(link, self.url):
                    # A thumbnail grid can fill the shortlist before its
                    # captions appear. Accept a label for an existing URL
                    # without admitting a ninth link or replacing a label.
                    if len(self.links) < 8 or (link in self.links and not self.links[link].strip()):
                        if not self.links.get(link, '').strip():
                            self.links[link] = (a.get('title') or '')[:300]
                        self.anchor = link
                else:
                    self.note_external_anchor(link, a.get('title') or '')
        if name == 'iframe' and 'nofollow' not in rel:
            embedded = a.get('src')
            if not embedded or embedded == 'about:blank':
                sources = {a.get(k) for k in ('data-src','data-litespeed-src','data-lazy-src') if a.get(k)}
                embedded = next(iter(sources)) if len(sources) == 1 else None
            self.note_public_embed(embedded, a.get('title') or '')
        if name == 'script':
            self.jsonld = (a.get('type') or '').lower() == 'application/ld+json'

    def handle_endtag(self, name):
        if name == 'template':
            self.template_depth = max(0,self.template_depth-1)
            return
        if self.template_depth:
            return
        if name == self.media_context:
            self.media_context = None
        if name == 'head':
            self.in_head = False
            self.head_closed = True
        if name == 'a':
            self.anchor = None
        if name == 'script':
            self.jsonld = False

    def handle_data(self, data):
        if self.template_depth:
            return
        if not self.jsonld:
            if self.anchor and data.strip():
                bucket = self.links if self.anchor in self.links else self.external_links
                bucket[self.anchor] = (
                    bucket[self.anchor] + ' ' + data.strip())[:300]
            return
        try:
            todo = [json.loads(data)]
        except ValueError:
            # A broken, unrelated script must not discard valid page metadata.
            # Still refuse alternative admission when JSON-LD is malformed.
            self.denied = True
            self.hard_denied = True
            return
        while todo:
            node = todo.pop()
            if isinstance(node, list):
                todo.extend(node)
            elif isinstance(node, dict):
                kinds = schema_types(node.get('@type'))
                if 'VideoObject' in kinds:
                    self.videos.append(node)
                    self.note_public_embed(node.get('embedUrl'), node.get('name'))
                    # Only explicitly declared page URLs, never player,
                    # stream, iframe, image or executable URLs. These are
                    # nominations and must be verified by the child job.
                    page_ref = node.get('mainEntityOfPage')
                    if isinstance(page_ref,dict):
                        page_ref = page_ref.get('url') or page_ref.get('@id')
                    for ref in (node.get('url'), page_ref):
                        if len(self.declared_links)>=8:
                            break
                        if not isinstance(ref,str) or len(ref)>2048:
                            continue
                        try:
                            link=urljoin(self.url,ref)
                            link=discovery_link_url(link)
                            if link != self.url and target(link,metadata_evidence=True):
                                name=node.get('name')
                                self.declared_links.setdefault(link,name[:300] if isinstance(name,str) else '')
                        except ValueError:
                            continue
                if kinds.intersection({'WebPage','ItemPage'}):
                    self.webpages.append(node)
                    if node.get('isAccessibleForFree') in (False,'false') or any(k in node for k in
                        ('requiresSubscription','regionsAllowed','ineligibleRegion','expires')):
                        self.access_restricted = True
                if any(word in kind for kind in kinds for word in ('Article', 'Blog', 'Posting', 'Review')):
                    self.denied = True
                    self.hard_denied = True
                todo.extend(node.values())

    def page_identity(self):
        """Require exact publisher identity and reject conflicting declarations."""
        declared = self.graph.get('og:url')
        if ((declared and declared != {self.url})
                or (self.canonical and set(self.canonical) != {self.url})):
            return False, False
        return True, bool(self.canonical or declared)

    def primary_description(self, video):
        """Only supply missing context after the existing single-video checks."""
        from .crawled_video_snapshot import normalized_description
        if 'description' in video:
            # An explicit empty or malformed declaration cannot be replaced.
            return normalized_description(video['description'])
        if (self.page_identity() != (True, True) or not self.primary or self.denied
                or self.head_titles != {video['name']} or len(self.head_descriptions) != 1):
            return None
        return normalized_description(next(iter(self.head_descriptions)))

    def primary_schema(self, video):
        """Recognize explicit schema main-entity binding, not arbitrary embeds."""
        def matches_page(reference):
            def page_id(value):
                return isinstance(value,str) and (value == self.url or value.startswith(self.url+'#'))
            if isinstance(reference,str):
                return page_id(reference)
            if isinstance(reference,dict):
                declared = reference.get('url')
                identifier = reference.get('@id')
                if 'url' in reference and declared != self.url:
                    return False
                if '@id' in reference and not (page_id(identifier) or
                        declared == self.url and isinstance(identifier,str) and identifier.startswith('#')):
                    return False
                return declared == self.url or page_id(identifier)
            return False
        if matches_page(video.get('mainEntityOfPage')):
            return True
        for page in self.webpages:
            if not matches_page(page):
                continue
            entity = page.get('mainEntity')
            if entity is video:
                return True
            ref = entity.get('@id') if isinstance(entity,dict) else entity
            vid = video.get('@id')
            # A graph-local identity may be referenced from a separate node.
            # No URL or identifier from the graph is ever fetched.
            if (isinstance(ref,str) and isinstance(vid,str) and ref == vid and
                    (vid == self.url or vid.startswith(self.url+'#') or vid.startswith('#'))):
                return True
        return False

    def graph_source(self):
        """Require a distinct player or a single active HTML video source."""
        keys = ('og:video', 'og:video:url', 'og:video:secure_url')
        players = set().union(*(self.graph.get(key, ()) for key in keys))
        if players:
            player = public_url(next(iter(players))) if len(players) == 1 else None
            if not player:
                return None
            path = urlsplit(player).path.lower()
            if (identity(player.split('?',1)[0]) == identity(self.url.split('?',1)[0])
                    or path.endswith(('.mp3','.wav','.jpg','.jpeg','.png','.gif','.webp','.pdf'))
                    or document_page(player) or video_navigation_url(player)):
                return None
            return 'player'
        if (self.native_count == 1 and self.native_source
                and self.canonical == [self.url] and len(self.og_types) == 1):
            return 'native'
        return None

    def observation(self, *, public_metadata=False):
        def reject(reason):
            if public_metadata:
                # Fixed reasons only. Never log paths, query parameters,
                # publisher fields, media links or exception messages.
                logging.info('Watch host=%s structured_exclusion=%s', urlsplit(self.url).hostname, reason)
            return None

        if len(self.videos) != 1 or self.opted_out or self.access_restricted:
            return None
        if self.native_count > 1:
            return reject('multiple_players')
        video = self.videos[0]
        if public_metadata:
            consistent, anchored = self.page_identity()
            explicit_primary = self.primary_schema(video)
            if (self.hard_denied or len(self.og_types)>1 or not consistent
                    or not (explicit_primary or self.primary and anchored)):
                return reject('primary')
        elif self.denied or not self.primary or self.canonical != [self.url]:
            return None
        if video.get('url', self.url) != self.url:
            return reject('identity')
        if (video.get('isAccessibleForFree') is not True
                and not (public_metadata and 'isAccessibleForFree' not in video)
                or any(k in video for k in ('expires', 'regionsAllowed', 'ineligibleRegion',
                                            'requiresSubscription'))):
            return reject('access')
        if 'hasPart' in video:
            return reject('has_part')
        if 'potentialAction' in video:
            # A publisher may describe seeking on an ordinary public page.
            # Ignore that instruction only for metadata on this canonical
            # page. It never supplies primary video, player or access proof.
            if (not public_metadata or self.canonical != [self.url]
                    or not same_page_action(video['potentialAction'], self.url)
                    or any(key in node for node in (video, *self.webpages)
                           for key in ('offers', 'conditionsOfAccess', 'actionAccessibilityRequirement'))):
                return reject('action')
        title = video.get('name')
        if not isinstance(title, str) or not title.strip() or len(title) > 300:
            return reject('title')
        seconds = duration_seconds(video.get('duration'))
        if not seconds and not public_metadata:
            return None
        player = public_url(video.get('embedUrl')) or public_url(video.get('contentUrl'))
        if not player:
            return reject('missing_player')
        corroborated = False
        if identity(player) == identity(self.url):
            # A link to the page itself cannot establish a video. A separate
            # video file declaration can support public metadata only. Never
            # request, expose or persist that file or upgrade rights or rating.
            if not public_metadata:
                return None
            source = public_url(video.get('contentUrl'))
            if not native_video_source(source, None, self.url):
                # Reuse the same independent player evidence as the graph
                # path only if it names this exact video on this exact page.
                if (self.denied or not self.primary or self.canonical != [self.url]
                        or self.graph.get('og:title') != {title} or not self.graph_source()):
                    return reject('self_player')
                corroborated = True
        thumb = video_thumbnail(video.get('thumbnailUrl'), title, self.url)
        if not thumb:
            return reject('thumbnail')
        if corroborated:
            logging.info('Watch host=%s result=corroborated_player', urlsplit(self.url).hostname)
        rating = video.get('contentRating')
        if video.get('isFamilyFriendly') is not True or rating not in ('TV-G', 'TV-Y', 'G'):
            rating = None
        published = None
        try:
            date = datetime.fromisoformat(video.get('uploadDate', ''))
            if date.tzinfo is not None and date <= datetime.now(timezone.utc):
                published = date
        except (TypeError, ValueError):
            pass
        # Accept only explicit machine-readable reuse licenses on the video
        # itself, not a page-level copyright claim or inferred permission.
        license_url = video.get('license')
        open_license = license_url if isinstance(license_url, str) and re.fullmatch(
            r'https://creativecommons\.org/(?:licenses/(?:by|by-sa)/(?:3\.0|4\.0)|publicdomain/(?:zero|mark)/1\.0)/?',
            license_url) else None
        description = self.primary_description(video)
        if public_metadata:
            if 'potentialAction' in video:
                logging.info('Watch host=%s result=same_page_action', urlsplit(self.url).hostname)
            # It is public metadata, not a reuse license or editorial approval.
            return Observation(title.strip(), thumb, seconds or None, None,
                tuple(self.links), published, external_links=tuple(self.external_links.items()),
                metadata_endpoint=self.url,description=description,link_titles=tuple(self.links.items()))
        return Observation(title.strip(), thumb, seconds, rating, tuple(self.links), published,
                           open_license, tuple(self.external_links.items()), description=description,
                           link_titles=tuple(self.links.items()))


    def graph_observation(self):
        """Publisher-declared single video, without guessing missing duration.

        Used only in the metadata-only public lane. No player fetch or reuse
        permission. An article, conflicting URL, multi-video or explicitly
        restricted page is not admitted by this fallback.
        """
        consistent, anchored = self.page_identity()
        if (self.denied or self.access_restricted or not self.primary or self.videos
                or not consistent or not anchored):
            return None
        def single(*keys):
            values = set().union(*(self.graph.get(k, ()) for k in keys))
            return next(iter(values)) if len(values) == 1 else None
        declared = self.graph.get('og:url')
        if declared and declared != {self.url}:
            return None
        title = single('og:title')
        thumb = video_thumbnail(single('og:image', 'og:image:secure_url'), title, self.url)
        if not isinstance(title,str) or len(title)>300 or self.native_count > 1:
            return None
        source = self.graph_source()
        if not source:
            return None
        if source == 'native':
            if 'og:image' not in self.graph and 'og:image:secure_url' not in self.graph:
                thumb = video_thumbnail(self.native_poster, title, self.url)
            if thumb:
                logging.info('Watch host=%s result=native_video', urlsplit(self.url).hostname)
        if not thumb:
            return None
        seconds = duration_seconds(single('video:duration')) or None
        from .crawled_video_snapshot import normalized_description
        return Observation(title.strip(), thumb, seconds, None, tuple(self.links), None,
                           external_links=tuple(self.external_links.items()), metadata_endpoint=self.url,
                           description=normalized_description(single('og:description')),
                           link_titles=tuple(self.links.items()))


class InconclusiveWatch(ValueError):
    """Keep public link candidates separate from verified video evidence."""
    def __init__(self, page, delay, *, include_declared=False):
        self.delay = delay
        super().__init__('watch evidence inconclusive')
        self.metadata_links = set(page.declared_links) if include_declared else set()
        self.links = dict((*page.links.items(), *page.external_links.items()))
        if include_declared:
            for url, title in page.declared_links.items():
                if title or url not in self.links:
                    self.links[url] = title
            # Head players can only nominate an independently verified child.
            # Inspect these after the full page and its directives are known.
            if len(self.metadata_links) < 8 and len(page.head_players) <= 8:
                watch = declared_player_watch(page.head_players)
                if watch and watch != page.url and target(watch):
                    self.links.setdefault(watch, '')
                    self.metadata_links.add(watch)


class DiscoveryLanding(InconclusiveWatch):
    """A non-video landing page is exhausted after extracting one-hop hints."""
    def __init__(self,page,delay):
        super().__init__(page,delay,include_declared=True)


class PermanentWatchMove(InconclusiveWatch):
    """Only a nomination; never fetch or serve the redirect target here."""
    def __init__(self, destination, delay):
        ValueError.__init__(self,'publisher watch URL moved')
        self.delay = delay
        self.links = {destination: ''}
        self.metadata_links = {destination}


def observe(url, origin, fetcher=fetch, sleep=time.sleep, *, public_metadata=False):
    # Queued jobs may originate from independent primary-video metadata.
    # The caller already selected the candidate; live evidence is still required.
    is_landing = public_metadata and landing_target(url)
    if metadata_only_origin(url):
        raise ValueError('publisher requires metadata-only observation')
    if (not target(url,metadata_evidence=True) and not is_landing) or not same_origin(url,origin):
        raise ValueError('outside publisher')
    if is_landing:
        from .video_crawl_runner import open_web_target
        if not open_web_target(url,discovery_landing=True):
            raise ValueError('outside publisher policy')
    policy = robots_policy(fetcher(origin + '/robots.txt', origin, MAX_ROBOTS))
    allowed, _, delay = policy
    if not allowed(url):
        logging.info('Watch host=%s result=robots_denied', urlsplit(origin).hostname)
        return None, delay
    sleep(delay)
    try:
        raw = fetcher(url, origin, 768 * 1024, accept='text/html', watch=True)
    except PublisherHTTPError as error:
        logging.info("Watch host=%s HTTP=%s", urlsplit(origin).hostname, error.status)
        if error.status in (301,308) and error.location and public_metadata:
            try:
                destination = urljoin(url,error.location)
            except ValueError:
                return None, delay
            # Permanent publisher redirects are new crawl nominations only.
            # Do not follow temporary/session redirects or admit the old URL.
            # The destination is independently leased and robots checked.
            from .video_crawl_runner import open_web_target
            if (destination != url and open_web_target(destination,metadata_evidence=True)
                    and (not same_origin(destination,origin) or allowed(destination))):
                raise PermanentWatchMove(destination,delay) from None
        if error.status in (401, 403, 404, 410, 451) or error.has_redirect:
            return None, delay
        raise
    # An empty response from the watch transport indicates an explicit
    # retention/access restriction or a non-HTML response.
    if not raw:
        logging.info("Watch host=%s result=transport_exclusion", urlsplit(origin).hostname)
        return None, delay
    page = WatchPage(url)
    page.feed(raw.decode('utf-8'))
    page.close()
    if page.opted_out or page.access_restricted:
        return None, delay
    if any(v.get('isAccessibleForFree') in (False,'false') or
           any(k in v for k in ('expires', 'regionsAllowed', 'ineligibleRegion',
                                'requiresSubscription')) for v in page.videos):
        return None, delay
    if is_landing:
        # Even valid embedded/single-video metadata on a document is never
        # served here. Only independently rechecked child watch pages qualify.
        logging.info('Discovery landing host=%s links=%d declared=%d',
                     urlsplit(origin).hostname,len(page.links)+len(page.external_links),
                     len(page.declared_links))
        raise DiscoveryLanding(page,delay)
    observation = page.observation()
    if observation is None and public_metadata:
        observation = page.observation(public_metadata=True) or page.graph_observation()
        # Only a genuinely inconclusive, non-conflicting public HTML page
        # can fall back to the registered same-origin publisher endpoint.
        # Explicit denial/withdrawal above can never reach this branch.
        if (observation is None and not page.hard_denied and not page.videos and page.native_count<=1
                and len(page.og_types)<=1
                and page.canonical in ([], [url]) and delay <= 10
                and page.graph.get('og:url', {url}) == {url}
                and len(set().union(*(page.graph.get(k, ()) for k in
                    ('og:video','og:video:url','og:video:secure_url')))) <= 1):
            from .video_provider_admission import (publisher_video_registry,
                declared_video_endpoint, video_endpoint, verify_video_response)
            try:
                # A publisher can advertise a video endpoint without being
                # listed in the registry. A linked endpoint requires a single
                # self-canonical page and no competing declaration. Keep at
                # most one request, using the same lease, policy and verifier.
                endpoint = None
                if page.canonical == [url] and len(page.oembed_links) == 1:
                    endpoint = declared_video_endpoint(url, next(iter(page.oembed_links)))
                if not endpoint:
                    endpoint = video_endpoint(url, publisher_video_registry())
                if endpoint:
                    record = verify_video_response(url, endpoint, fetcher=fetcher,
                                                   sleeper=sleep, policy=policy)
                    if record:
                        observation = Observation(record[4], record[5], record[6],
                                                  None, (), None, metadata_endpoint=endpoint,
                                                  description=record[10] if len(record)>10 else None)
                        logging.info('Watch host=%s result=publisher_json', urlsplit(origin).hostname)
            except Exception as error:
                logging.info('Watch host=%s publisher_json=%s',
                             urlsplit(origin).hostname, type(error).__name__)
    if observation is None:
        # A different schema, generic OG type or missing metadata does not
        # establish withdrawal. Retry without refreshing the old timestamp.
        logging.info('Watch host=%s primary=%s videos=%d canonical=%s links=%d '
                     'declared=%d main_entity=%s conflict=%s',
                     urlsplit(origin).hostname, page.primary, len(page.videos),
                     page.canonical == [url], len(page.links)+len(page.external_links),
                     len(page.declared_links), len(page.videos)==1 and page.primary_schema(page.videos[0]),
                     page.hard_denied or not page.page_identity()[0])
        raise InconclusiveWatch(page, delay, include_declared=public_metadata)
    return observation, delay
