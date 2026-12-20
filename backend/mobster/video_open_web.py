"""Schedule bounded archive hints through the shared PostgreSQL frontier."""
import logging

from .video_discovery_providers import Provider
from .video_snapshot_hints import read_prefix, snapshot_candidates


def discover_once(connect, *, reader=read_prefix, public_metadata=False):
    """Discover new origins and schedule public hints in the existing frontier."""
    from .video_demand import reserve
    from .video_frontier import enqueue, enqueue_metadata_only
    from .video_crawl_runner import nominate_open_web, open_web_target
    with connect() as db:
        if not reserve(db, Provider('open-web-wat', lambda _: (), 21600)):
            return 0
    titles = {}
    urls = snapshot_candidates(reader=reader, samples=8, titles=titles)
    # Registration is scheduling, not a license or editorial certification.
    # The existing worker rechecks robots and network policy before fetching.
    with connect() as db:
        discovered = nominate_open_web(db, urls, metadata_evidence=True)
        queued = enqueue(db, tuple(url for url in urls if open_web_target(url, metadata_evidence=True)),
                         0, metadata_evidence=True, hint_titles=titles)
        if public_metadata:
            # A WAT-discovered watch page subject to metadata-only policy is
            # ineligible for the HTML frontier. Reuse the same leased JSON
            # observer, per-host budget, explicit disables and withdrawal path.
            queued += enqueue_metadata_only(db,urls,0,hint_titles=titles)
    logging.info('Open web snapshot candidates=%d new_origins=%d queued=%d',
                 len(urls), discovered, queued)
    return queued
