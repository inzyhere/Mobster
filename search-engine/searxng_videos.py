# SPDX-License-Identifier: AGPL-3.0-or-later
"""SearXNG Videos CLI. Read one UTF-8 phrase per line and emit only video leads."""
import json
import logging
from pathlib import Path
import sys
from urllib.parse import parse_qsl, urlencode, urlsplit

ENGINES = ('dailymotion', 'sepiasearch')


def global_request(request):
    """The pinned Dailymotion engine maps 'all' to an English-only filter."""
    def build(phrase, params):
        result = request(phrase, params)
        if result and params['searxng_locale'] == 'all':
            url = urlsplit(params['url'])
            pairs = parse_qsl(url.query, keep_blank_values=True)
            params['url'] = url._replace(query=urlencode(
                [(k, v) for k, v in pairs if k != 'languages'])).geturl()
        return result
    return build


def video_leads(hits):
    """Use spare slots on the same page without displacing Sepia's ten leads."""
    rows = [[hit.engine, hit.url, hit.title[:300]] for hit in hits
            if hit.engine in ENGINES and hit.url and len(hit.url) <= 2048 and hit.title]
    remaining = 20 - min(10, sum(row[0] == 'sepiasearch' for row in rows))
    selected = []
    for row in rows:
        if row[0] == 'dailymotion':
            if not remaining:
                continue
            remaining -= 1
        selected.append(row)
        if len(selected) == 20:
            break
    return selected


def load_search():
    logging.disable(logging.CRITICAL)
    sys.path.insert(0, str(Path(__file__).resolve().parent / 'searxng'))
    from flask import Flask
    from searx import settings
    from searx.engines import engines as loaded_engines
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
            config['page_size'] = 20
        engines.append(config)
    settings['outgoing']['request_timeout'] = 8.0
    initialize(engines, enable_metrics=False)
    dailymotion = loaded_engines.get('dailymotion')
    if dailymotion is not None:
        dailymotion.request = global_request(dailymotion.request)
    app = Flask(__name__)

    def search(phrase):
        query = SearchQuery(phrase, [EngineRef(name, 'videos') for name in ENGINES],
                            lang='all', safesearch=1)
        with app.test_request_context():
            results = Search(query).search()
        hits = results.get_ordered_results()
        if not hits and results.unresponsive_engines:
            return None
        return video_leads(hits)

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
