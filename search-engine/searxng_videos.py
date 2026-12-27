# SPDX-License-Identifier: AGPL-3.0-or-later
"""SearXNG Videos CLI. Read one UTF-8 phrase per line and emit only video leads."""
import json
import logging
from pathlib import Path
import sys

ENGINES = ('dailymotion', 'sepiasearch')


def load_search():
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
    app = Flask(__name__)

    def search(phrase):
        query = SearchQuery(phrase, [EngineRef(name, 'videos') for name in ENGINES],
                            lang='all', safesearch=1)
        with app.test_request_context():
            results = Search(query).search()
        hits = results.get_ordered_results()
        if not hits and results.unresponsive_engines:
            return None
        return [[hit.engine, hit.url, hit.title[:300]] for hit in hits[:20]
                if hit.engine in ENGINES and hit.url and len(hit.url) <= 2048 and hit.title]

    return search


def main():
    search = load_search()
    while True:
        line = sys.stdin.buffer.readline(402)
        if not line:
            return
        phrase = line.decode('utf-8').strip()
        if not 1 <= len(phrase) <= 100 or len(line) > 401:
            raise SystemExit(2)
        # Each invocation constructs a fresh query, context and result set.
        result = search(phrase)
        sys.stdout.buffer.write(json.dumps(result, ensure_ascii=False).encode('utf-8') + b'\n')
        sys.stdout.buffer.flush()
        del line, phrase, result


if __name__ == '__main__':
    main()
