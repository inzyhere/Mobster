# SPDX-License-Identifier: AGPL-3.0-or-later
"""Single-use SearXNG Videos CLI. Read one phrase and emit only video leads."""
import json
import logging
from pathlib import Path
import sys

ENGINES = ('dailymotion', 'sepiasearch')


def search(phrase):
    logging.disable(logging.CRITICAL)
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'searxng'))
    from flask import Flask
    from searx import settings
    from searx.search import Search, initialize
    from searx.search.models import EngineRef, SearchQuery

    engines = []
    for entry in settings['engines']:
        if entry['name'] not in ENGINES:
            continue
        config = dict(entry, timeout=8.0, retries=0, impersonate='none',
                      headers={'User-Agent': 'MobsterVideoBot/1.0 (+https://search.mobster.online/)'})
        if entry['name'] == 'dailymotion':
            # Keep the family filter. A general search is not a kids-only catalogue.
            config['safesearch_params'] = {0: {}, 1: {}, 2: {}}
        engines.append(config)
    settings['outgoing']['request_timeout'] = 8.0
    initialize(engines, enable_metrics=False)
    query = SearchQuery(phrase, [EngineRef(name, 'videos') for name in ENGINES],
                        lang='all', safesearch=1)
    with Flask(__name__).test_request_context():
        results = Search(query).search()
    hits = results.get_ordered_results()
    if not hits and results.unresponsive_engines:
        raise SystemExit(1)
    return [[hit.engine, hit.url, hit.title[:300]] for hit in hits[:20]
            if hit.engine in ENGINES and hit.url and len(hit.url) <= 2048 and hit.title]


if __name__ == '__main__':
    phrase = sys.stdin.buffer.read(401).decode('utf-8').strip()
    if not 1 <= len(phrase) <= 100:
        raise SystemExit(2)
    print(json.dumps(search(phrase), ensure_ascii=False))
