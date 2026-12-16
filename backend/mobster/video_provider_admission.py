"""Bounded automatic PeerTube metadata admission, never a playback grant.

Sepia hits are hints. Independently query the original public PeerTube API
using the existing DNS-pinned, robots-aware transport. No arbitrary stream
URL, credentials, HTML execution, or per-publisher editorial trust.
"""
import json
import re
import time
import uuid
from datetime import datetime, timezone
from urllib.parse import urlsplit

from .video_provider_discovery import normalize_video
from .video_search import duration_seconds, episode, identity, public_url, row, specific_video_metadata
from .video_sitemap_crawler import MAX_ROBOTS, fetch, robots_policy

REVIEW_SOURCE = 'peertube-public-api-v1'


def verify_peer(hit, *, fetcher=fetch, sleeper=time.sleep):
    try:
        uid = str(uuid.UUID(hit['provider_video_uuid']))
        url = public_url(hit['url'])
        if not url or uid != hit['provider_video_uuid']:
            return None
        p = urlsplit(url)
        if p.query or p.netloc != p.hostname or not (
                p.path == '/videos/watch/' + uid or
                re.fullmatch(r'/w/[A-Za-z0-9_-]{8,64}', p.path)):
            return None
        origin = 'https://' + p.hostname
        endpoint = origin + '/api/v1/videos/' + uid
        allowed, _, delay = robots_policy(fetcher(origin + '/robots.txt', origin, MAX_ROBOTS))
        if not allowed(url) or not allowed(endpoint):
            return None
        sleeper(delay)
        data = json.loads(fetcher(endpoint, origin, 512 * 1024, accept='application/json'))
        if not isinstance(data, dict) or data.get('uuid') != uid or data.get('isLocal') is not True:
            return None
        video = normalize_video(data, 'home')
        if not video or identity(video['sourcePage']) != identity(url):
            return None
        state = data.get('state')
        if not isinstance(state, dict) or type(state.get('id')) is not int or state['id'] != 1:
            return None
        if data.get('isFamilyFriendly') is False:
            return None
        thumb = data.get('thumbnailPath')
        if not isinstance(thumb, str) or thumb.startswith('//') or not re.fullmatch(r'/[A-Za-z0-9_./~-]+', thumb) or set(thumb.split('/')) & {'.', '..'}:
            return None
        thumbnail = public_url(origin + thumb)
        seconds = duration_seconds(data.get('duration'))
        candidate = row(video['title'], url, thumbnail=thumbnail, duration=seconds,
                        published=data.get('publishedAt'), creator=video.get('creator'), provider='PeerTube')
        if not candidate or not thumbnail or not seconds or not specific_video_metadata(candidate['title'], url, thumbnail):
            return None
        # Preserve independently returned publisher data, not the search hint.
        date = None
        try:
            date = datetime.fromisoformat((candidate['published_at'] or '').replace('Z', '+00:00'))
            if date.tzinfo is None or date > datetime.now(timezone.utc):
                date = None
        except ValueError:
            pass
        return (identity(url), url, endpoint, p.hostname, candidate['title'], thumbnail,
                seconds, date, *(episode(candidate['title']) or (None, None)))
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def persist_peer(db, record):
    """Short-lived provider-screened admission; preserve operator decisions.

    Non-NSFW plus public/open-license/published checks are provider evidence,
    not a human content review. Never modify an existing unrelated decision.
    """
    key, url, endpoint, domain, title, thumb, seconds, date, season, number = record
    with db.transaction(), db.cursor() as cur:
        cur.execute("""SELECT 1 FROM mobster_video_crawl_source
            WHERE origin=%s AND NOT enabled""", ('https://' + domain,))
        if cur.fetchone():
            return False
        cur.execute("""INSERT INTO mobster_video_search_document AS d
            (canonical_key,watch_url,publisher_sitemap,domain,title,thumbnail_url,duration_seconds,
             published_at,season_number,episode_number,observed_at,admission_kind)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp(),'primary_watch')
            ON CONFLICT(canonical_key) DO UPDATE SET
                watch_url=excluded.watch_url,publisher_sitemap=excluded.publisher_sitemap,
                title=excluded.title,thumbnail_url=excluded.thumbnail_url,
                duration_seconds=excluded.duration_seconds,published_at=excluded.published_at,
                season_number=excluded.season_number,episode_number=excluded.episode_number,
                observed_at=excluded.observed_at,admission_kind='primary_watch'
            WHERE d.domain=excluded.domain AND d.observed_at<=excluded.observed_at
                AND NOT EXISTS (SELECT 1 FROM mobster_video_search_safety_review r
                    WHERE r.canonical_key=d.canonical_key
                    AND (r.review_source<>%s OR r.classification<>'general'))
            RETURNING observed_at""", (*record, REVIEW_SOURCE))
        observed = cur.fetchone()
        if not observed:
            return False
        cur.execute("""INSERT INTO mobster_video_search_safety_review AS r
            (canonical_key,reviewed_observed_at,reviewed_watch_url,reviewed_title,
             reviewed_thumbnail_url,classification,review_source,reviewed_at,expires_at)
            VALUES (%s,%s,%s,%s,%s,'general',%s,now(),now()+interval '24 hours')
            ON CONFLICT(canonical_key) DO UPDATE SET
                reviewed_observed_at=excluded.reviewed_observed_at,
                reviewed_watch_url=excluded.reviewed_watch_url,reviewed_title=excluded.reviewed_title,
                reviewed_thumbnail_url=excluded.reviewed_thumbnail_url,
                reviewed_at=excluded.reviewed_at,expires_at=excluded.expires_at
            WHERE r.review_source=%s AND r.classification='general'
                AND r.rating_origin IS NULL AND r.reviewed_observed_at<=excluded.reviewed_observed_at
            RETURNING canonical_key""",
            (key, observed[0], url, title, thumb, REVIEW_SOURCE, REVIEW_SOURCE))
        if not cur.fetchone():
            raise ValueError('concurrent or existing review takes precedence')
    return True


def verify_public_watch(hit, *, observer=None):
    """Independently inspect a public watch page with explicit reuse evidence.

    An unknown origin cannot grant itself trusted editorial review. This
    returns indexable metadata only, not a public general-audience result.
    """
    from .video_watch import observe, target
    url = hit.get('url')
    if not isinstance(url, str) or not target(url):
        return None
    p = urlsplit(url)
    origin = 'https://' + p.hostname
    observation, _ = (observer or observe)(url, origin)
    if observation is None or not observation.open_license:
        return None
    return (identity(url), url, url, p.hostname, observation.title,
            observation.thumbnail, observation.duration, observation.published,
            *(episode(observation.title) or (None, None)))


def persist_public_watch(db, record):
    """Index an independently observed public video without inventing a review.

    Never replace an existing reviewed item, including a blocked decision.
    Never add or modify publisher crawler grants.
    """
    with db.transaction(), db.cursor() as cur:
        cur.execute("""SELECT 1 FROM mobster_video_crawl_source
            WHERE origin=%s AND NOT enabled""", ('https://' + record[3],))
        if cur.fetchone():
            return False
        cur.execute("""INSERT INTO mobster_video_search_document AS d
            (canonical_key,watch_url,publisher_sitemap,domain,title,thumbnail_url,
             duration_seconds,published_at,season_number,episode_number,
             observed_at,admission_kind)
            VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,clock_timestamp(),'primary_watch')
            ON CONFLICT(canonical_key) DO UPDATE SET
                watch_url=excluded.watch_url,publisher_sitemap=excluded.publisher_sitemap,
                title=excluded.title,thumbnail_url=excluded.thumbnail_url,
                duration_seconds=excluded.duration_seconds,published_at=excluded.published_at,
                season_number=excluded.season_number,episode_number=excluded.episode_number,
                observed_at=excluded.observed_at,admission_kind=excluded.admission_kind
            WHERE d.domain=excluded.domain AND d.observed_at<=excluded.observed_at
              AND NOT EXISTS (SELECT 1 FROM mobster_video_search_safety_review r
                              WHERE r.canonical_key=d.canonical_key)
            RETURNING canonical_key""", record)
        return cur.fetchone() is not None
