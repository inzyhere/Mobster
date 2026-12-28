# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exercise the CLI without a network, worker process or search credentials."""
from pathlib import Path
import runpy
from types import SimpleNamespace
import unittest
from urllib.parse import parse_qs, urlencode, urlsplit


cli = runpy.run_path(str(Path(__file__).resolve().parents[1] / 'searxng_videos.py'))


class GlobalLeadTests(unittest.TestCase):
    def test_global_locale_omits_only_the_engine_language_default(self):
        def upstream(phrase, params):
            if not phrase:
                return False
            params['url'] = 'https://api.dailymotion.com/videos?' + urlencode({
                'search': phrase, 'languages': 'en', 'family_filter': 'true',
                'private': 'false', 'password_protected': 'false', 'page': 1})
            return params

        request = cli['global_request'](upstream)
        for locale in ('all', 'en'):
            params = {'searxng_locale': locale}
            phrase = 'कला और विज्ञान'
            self.assertIs(request(phrase, params), params)
            parsed = parse_qs(urlsplit(params['url']).query)
            expected = {'search': [phrase], 'family_filter': ['true'], 'private': ['false'],
                        'password_protected': ['false'], 'page': ['1']}
            if locale != 'all':
                expected['languages'] = ['en']
            self.assertEqual(parsed, expected)
        self.assertFalse(request('', {'searxng_locale': 'all'}))

    def test_deeper_first_page_protects_federated_results_and_order(self):
        def hit(engine, i):
            return SimpleNamespace(engine=engine, url='https://example.org/watch/'+str(i), title='x'*400)
        direct = [hit('dailymotion', i) for i in range(20)]
        peers = [hit('sepiasearch', i) for i in range(20,30)]
        for count in (0, 3, 10):
            result = cli['video_leads']([hit('other', 42), *direct, *peers[:count]])
            self.assertEqual([url for _,url,_ in result],
                             [h.url for h in direct[:20-count]+peers[:count]])
            self.assertEqual(len(result), 20)
            self.assertTrue(all(len(title)==300 for _,_,title in result))
