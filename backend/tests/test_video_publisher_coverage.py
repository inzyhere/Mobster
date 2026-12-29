"""End-to-end public search pagination with multiple independently verified sources."""
import json
import unittest
from unittest.mock import MagicMock, patch
from urllib.parse import urlencode

from backend.mobster.search_gateway import SearchGateway
from backend.mobster.video_search import row


def video(host, index, title='Ocean currents'):
    return row(title, f'https://{host}.example.org/watch/{index}', provider='verified')


class PublisherCoverageTests(unittest.TestCase):
    def setUp(self):
        self.service = MagicMock()
        self.service.consider.return_value = ('discovering', ('ticket',))
        self.service.progress.return_value = ('partial', None)
        self.service.recent_catalogue.return_value = []
        self.service.recent_keys.return_value = ('key',)
        self.search = SearchGateway(None, enabled=True, public_index=True,
            discovery=self.service, cursor_secret=b'x'*32, index_connection_factory=MagicMock())
        self.lexical = self.enterContext(patch('backend.mobster.video_index.search_index',
                                             return_value=([], False)))
        self.fresh = self.enterContext(patch('backend.mobster.video_index.verified_discoveries',
                                           return_value=[]))

    def request(self, limit, page=0, cursor=None, q='ocean currents', kind='video', status='200 OK'):
        params = dict(q=q, limit=limit, page=page, kind=kind)
        if cursor:
            params['cursor'] = cursor
        start = MagicMock()
        result = self.search({'PATH_INFO':'/search', 'REQUEST_METHOD':'GET',
                              'QUERY_STRING':urlencode(params)}, start)
        self.assertEqual(start.call_args.args[0], status)
        return json.loads(result[0])

    def walk(self, limit, **kw):
        pages, cursor = [], None
        for n in range(101):
            data = self.request(limit, n, cursor, **(kw if n==0 else {}))
            pages.append(data['results'])
            self.assertLessEqual(len(data['results']), limit)
            cursor = data['next_cursor']
            self.assertEqual(data['has_more'], bool(cursor))
            if not cursor:
                return pages
            self.assertLessEqual(len(cursor), 2048)
        self.fail('cursor did not terminate')

    def test_multiple_hosts_survive_exact_title_flood_and_cursor_boundary(self):
        catalog = [video('a', n, 'Ocean currents' if n < 6 else 'Ocean currents explained')
                   for n in range(17)]
        cache = [video('b', i, 'Ocean currents documentary') for i in range(3)]
        cache += [video(h, i, 'Investigating ocean currents') for i, h in enumerate('cbdb', 3)]
        self.service.recent_catalogue.return_value = catalog
        self.lexical.return_value = (cache, False)
        pages = self.walk(20, kind='refresh')
        self.assertEqual([len(page) for page in pages], [20,4])
        self.assertEqual(len({r['domain'] for r in pages[0][:4]}),4)
        self.assertEqual(pages[0][0]['url'],catalog[0]['url'])
        self.assertCountEqual([r['url'] for page in pages for r in page],
                              [r['url'] for r in catalog + cache])
        self.service.dispatch.assert_not_called()

    def test_every_live_host_across_pages_and_beyond_old_seen_window(self):
        web = [video('web'+str(n),n,'All about ocean currents') for n in range(48)]
        catalog = [video('a', n) for n in range(20)]
        self.fresh.return_value = web
        self.service.recent_catalogue.return_value = catalog
        self.lexical.return_value = ([video('b',0)],False)
        pages = self.walk(1)
        self.assertEqual(len(pages),69)
        self.assertCountEqual([r['url'] for page in pages for r in page],
                              [r['url'] for r in web+catalog+[video('b',0)]])
        self.service.consider.assert_called_once()
        self.service.dispatch.assert_called_once()

    def test_replay_checks_current_evidence_and_cannot_inject_late_hits(self):
        self.lexical.return_value=([video('b',0)],False)
        self.fresh.return_value=[video('x',1,'Ocean currents from space'),video('y',2,'Ocean currents over time')]
        self.service.recent_catalogue.return_value=[video('a',9,'Ocean currents overview')]
        first=self.request(1)
        self.assertTrue(first['has_more'])
        cursor=first['next_cursor']
        self.request(1,1,cursor,q='another subject',status='400 Bad Request')
        self.request(1,1,cursor[:-1]+('x' if cursor[-1]!='x' else 'y'),status='400 Bad Request')
        # X was withdrawn, the catalogue expired, and Z arrived after page zero.
        self.fresh.return_value=[video('z',4),self.fresh.return_value[1]]
        self.service.recent_catalogue.return_value=[]
        second=self.request(1,1,cursor)
        self.assertEqual([r['domain'] for r in second['results']],['y.example.org'])
        self.assertFalse(second['has_more'])
        self.service.dispatch.assert_called_once()

    def test_coverage_diagnostics_are_aggregate_only(self):
        self.lexical.return_value = ([video('cached',0)],False)
        self.fresh.return_value = [video('fresh',1,'Ocean currents documentary')]
        with self.assertLogs('gunicorn.error', level='INFO') as logs:
            self.request(1)
        payload = '\n'.join(logs.output)
        self.assertIn('ranked_hosts=2 served_hosts=1 top5_hosts=1 rows=1',payload)
        self.assertNotIn('example.org',payload)
        self.assertNotIn('ocean currents',payload.lower())
        self.assertNotIn('/watch/',payload)

    def test_temporary_recall_failure_keeps_cursor_retryable(self):
        self.lexical.return_value = ([video('cached',0)], False)
        self.fresh.return_value = [video('fresh',1,'Ocean currents documentary')]
        first = self.request(1)
        self.assertTrue(first['has_more'])
        cursor = first['next_cursor']
        self.fresh.side_effect = RuntimeError('temporary connection failure')
        self.request(1,1,cursor,status='503 Service Unavailable')
        self.fresh.side_effect = None
        second = self.request(1,1,cursor)
        self.assertEqual([r['domain'] for r in second['results']], ['fresh.example.org'])
        self.assertFalse(second['has_more'])
        self.service.dispatch.assert_called_once()

    def test_single_publisher_loses_no_rows_and_alias_is_not_an_extra_host(self):
        catalog=[video('a',i) for i in range(20)]
        self.service.recent_catalogue.return_value=catalog
        self.fresh.return_value=[video('www.a',10),video('a',20,'Ocean currents explained')]
        pages=self.walk(5)
        self.assertEqual([len(p) for p in pages],[5,5,5,5,1])
        self.assertEqual(len({r['video_id'] for p in pages for r in p}),21)

    def test_numbered_and_partial_matches_do_not_displace_exact_titles(self):
        q='ocean currents 2'
        self.lexical.return_value=([video('a',1,q),video('a',2,q),
                                   video('b',3,'More about ocean currents 2')],False)
        self.assertEqual([r['domain'] for r in self.request(3,q=q)['results']],
                         ['a.example.org','a.example.org','b.example.org'])
        self.lexical.return_value=([video('a',1),video('a',2),video('b',3,'Currents in the ocean')],False)
        self.assertEqual([r['domain'] for r in self.request(3)['results']],
                         ['a.example.org','a.example.org','b.example.org'])


class WebHintRotationTests(unittest.TestCase):
    def test_full_direct_window_does_not_hide_new_publisher_hints(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        from backend.mobster.video_frontier import available_web_hints
        direct = [f'https://busy.example.org/watch/{i}' for i in range(36)]
        pages = [f'https://publisher{i}.example.org/programmes/lesson' for i in range(18)]
        hints = _web_shortlist([dict(title='Ocean currents', url=url)
                                for url in direct + pages], 'ocean currents', page_limit=100)
        db = MagicMock()
        queued = set()
        withheld = pages[-1]
        for turn in range(10):
            db.execute.return_value = [(u, 'blocked' if u == withheld else
                                         'queued' if u in queued else None)
                                        for u in direct + pages]
            batch = [r['url'] for r in available_web_hints(db, hints)]
            self.assertLessEqual(len(batch), 24)
            self.assertNotIn(withheld, batch)
            self.assertTrue(set(r['url'] for r in hints).issubset(batch))
            if turn == 0:
                self.assertGreaterEqual(len(set(batch).intersection(pages)), 8)
            queued.update(batch)
            if queued == set(direct + pages) - {withheld}:
                break
        self.assertEqual(queued, set(direct + pages) - {withheld})
