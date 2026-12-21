"""No external calls. Install pgserver==0.1.4 for disposable PostgreSQL integration tests."""
import json
from concurrent.futures import ThreadPoolExecutor
import os
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from backend.mobster.migrations import apply_migrations, migration_status
from backend.mobster.search_gateway import SearchGateway
from backend.mobster.video_demand import Discovery, insufficient
from backend.mobster.video_crawl_runner import register
from backend.mobster.video_index import import_documents
from backend.mobster.video_discovery_providers import keyword, providers, Provider
from backend.mobster.video_frontier import enqueue, claim, finish, run_one
from backend.mobster.video_safety_review import apply_reviews, coverage
from backend.mobster.video_search import identity, rank, row
from backend.mobster.video_watch import WatchPage, target, observe

try:
    import pgserver
    import psycopg
except ImportError:
    pgserver = None


ORIGIN = 'https://media.example.org'
URL = ORIGIN + '/watch/1'


def page(**changes):
    data = {'@type': 'VideoObject', 'name': 'Ocean currents',
            'isAccessibleForFree': True, 'duration': 'PT3M',
            'embedUrl': ORIGIN+'/player/1', 'thumbnailUrl': ORIGIN+'/picture.jpg',
            'isFamilyFriendly': True, 'contentRating': 'TV-G'}
    data.update(changes)
    return (f'<link rel="canonical" href="{URL}"><meta property="og:type" content="video.other">'
            f'<script type="application/ld+json">{json.dumps(data)}</script>'
            '<a href="/watch/next"></a><a href="https://other.example.org/watch/2"></a>')


def parse(html):
    parser = WatchPage(URL)
    parser.feed(html)
    parser.close()
    return parser.observation()


class WatchTests(unittest.TestCase):
    def test_malformed_anchors_do_not_hide_later_video_evidence_or_directives(self):
        prefix=('<a href="https://[">Broken</a><a href="/watch/first">First</a>'
                '<a href="https://example.org:bad/watch/9">Bad port</a>'
                '<a href="/watch/hidden" rel="nofollow">Hidden</a>')
        result=parse(prefix+page())
        self.assertEqual(result.links,(ORIGIN+'/watch/first', ORIGIN+'/watch/next'))
        self.assertIsNone(parse(prefix+page()+'<meta name="robots" content="noindex">'))
        self.assertIsNone(parse(prefix+page()+'<meta name="MobsterBot" content="nofollow">'))

    def test_invalid_links_never_consume_the_eight_watch_page_slots(self):
        html=''.join(f'<a href="https://[">{n}</a><a href="/watch/{n}"></a>'
                     for n in range(10,22))
        self.assertEqual(parse(html+page()).links,tuple(ORIGIN+f'/watch/{n}' for n in range(10,18)))

    def test_evidence_and_conservative_uncertainty(self):
        self.assertEqual(parse(page()).links, (ORIGIN+'/watch/next',))
        for change in ({'isFamilyFriendly': False}, {'contentRating': 'PG'}, {'contentRating': None}):
            self.assertIsNone(parse(page(**change)).rating)
        for change in ({'url': URL+'2'}, {'regionsAllowed': ['US']}, {'embedUrl': None},
                       {'isAccessibleForFree': False}, {'thumbnailUrl': ORIGIN+'/logo.png'}):
            self.assertIsNone(parse(page(**change)))
        for html in (page()+page(), page().replace('video.other', 'article'),
                     page()+'<meta name="robots" content="noindex">'):
            self.assertIsNone(parse(html))

    def test_private_or_non_video_targets(self):
        for url in (URL+'?token=example', URL+'/../secret', URL+'#player', URL+'.mp4',
                    'https://127.0.0.1/watch/1', ORIGIN+'/articles/watch/2', ORIGIN):
            self.assertFalse(target(url))

    def test_robots_denial_before_fetch(self):
        requests = []
        def deny(url, *args, **kwargs):
            requests.append(url)
            return b'User-agent: *\nDisallow: /watch/'
        self.assertIsNone(observe(URL, ORIGIN, fetcher=deny)[0])
        self.assertEqual(requests, [ORIGIN+'/robots.txt'])

    def test_identifier_and_history_exclusion(self):
        for private in ('alice@example.org', 'phone 1234', 'my medical record',
                        'https://example.com', 'PASSWORD ocean', 'میرا پاسورڈ', 'ocean_567'):
            self.assertIsNone(keyword(private))
        for query in ('ocean currents', 'विज्ञान प्रयोग', 'کرکٹ', '料理'):
            self.assertEqual(len(keyword(query).split()), 1)
        with patch.dict(os.environ, {'MOBSTER_BRAVE_SEARCH_KEY':'unused'}, clear=True):
            self.assertEqual([p.name for p in providers()], ['sepia', 'archive'])

    def test_tavily_deployed_key_requires_grant_and_keeps_basic_search(self):
        from backend.mobster.video_discovery_providers import tavily
        from backend.mobster import video_discovery_providers as adapters
        with patch.dict(os.environ, {'MOBSTER_TAVILY_API_KEY':'fixture'}, clear=True):
            self.assertEqual([p.name for p in providers()], ['sepia', 'archive'])
        with patch.dict(os.environ, {'MOBSTER_TAVILY_API_KEY':'fixture',
                                    'MOBSTER_FREE_URL_DISCOVERY':'tavily'}, clear=True):
            self.assertIn('tavily', [p.name for p in providers()])
            usage = {'account': {'current_plan':'Researcher', 'plan_usage':10,
                                 'plan_limit':1000, 'paygo_usage':0, 'paygo_limit':0},
                     'key': {'usage':10, 'limit':100}}
            with patch.object(adapters, '_request', side_effect=[usage, {'results':[]}]) as request:
                self.assertEqual(list(tavily('ocean')), [])
                self.assertEqual(request.call_args_list[0].args[0], 'https://api.tavily.com/usage')
                self.assertEqual(request.call_args.args[1]['Authorization'], 'Bearer fixture')
                body=json.loads(request.call_args.args[2])
                self.assertEqual(body['search_depth'], 'basic')
                self.assertFalse(body['auto_parameters'])
            for changes in ({'paygo_limit':None}, {'paygo_limit':100},
                            {'plan_usage':999}, {'current_plan':'Bootstrap'}):
                denied = {**usage, 'account': {**usage['account'], **changes}}
                with patch.object(adapters, '_request', return_value=denied) as request:
                    with self.assertRaises(ValueError):
                        tavily('ocean')
                    self.assertEqual(request.call_count, 1)
            with patch.object(adapters, '_request', return_value={**usage, 'key':{'usage':10,'limit':10}}) as request:
                with self.assertRaises(ValueError):
                    tavily('ocean')
                self.assertEqual(request.call_count, 1)
        with patch.dict(os.environ, {'MOBSTER_TAVILY_API_KEY':'fixture',
                                    'MOBSTER_TAVILY_KEY':'different',
                                    'MOBSTER_FREE_URL_DISCOVERY':'tavily'}, clear=True):
            self.assertNotIn('tavily', [p.name for p in providers()])

    def test_format_and_language_variants(self):
        cases = [('ocean interviews', 'Ocean interview'),
                 ('camera tutorials in hindi', 'Camera ट्यूटोरियल हिंदी')]
        for query, title in cases:
            self.assertTrue(rank(query, [row(title, URL, provider='fixture')]))

    def test_intent_not_overridden_by_semantics(self):
        candidate = row('Ocean trailer', URL, provider='fixture')
        self.assertFalse(rank('Ocean full movie', [candidate], semantic_keys=[identity(URL)]))
        self.assertTrue(insufficient('Ocean', [candidate]*10))


@unittest.skipUnless(pgserver is not None, 'optional pgserver not installed')
class DurableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.pg = pgserver.get_server(cls.temp.name)
        with cls.connect() as db:
            apply_migrations(db)
            assert not apply_migrations(db)
            assert migration_status(db)['ready']

    @classmethod
    def tearDownClass(cls):
        cls.pg.cleanup()
        cls.temp.cleanup()

    @classmethod
    def connect(cls):
        return psycopg.connect(cls.pg.get_uri())

    def setUp(self):
        with self.connect() as db:
            db.execute("""TRUNCATE mobster_video_crawl_source, mobster_video_demand,
                mobster_video_provider_budget, mobster_video_search_document CASCADE""")
            db.execute("""INSERT INTO mobster_video_crawl_source
                (origin,enabled,watch_allowed,editorial_ratings) VALUES (%s,true,true,true)""", (ORIGIN,))
        self.calls = []
        def lookup(term):
            self.calls.append(term)
            return [row('Ocean currents', URL, provider='fixture')]*2
        def fail(term):
            raise TimeoutError()
        self.service = Discovery(self.connect, b'x'*32,
            [Provider('ok', lookup, 10), Provider('fail', fail, 10)])
        self.addCleanup(self.service.workers.shutdown)
        self.addCleanup(self.service.network.shutdown)

    def search(self, query='ocean currents', **params):
        api = SearchGateway(None, enabled=True, safe_only=True, index_connection_factory=self.connect,
                            cursor_secret=b'x'*32, discovery=self.service)
        status = []
        body = api(dict(PATH_INFO='/search', REQUEST_METHOD='GET', QUERY_STRING=urlencode(dict(q=query, **params))),
                   lambda code, headers: status.append(code))
        self.assertEqual(status, ['200 OK'])
        return json.loads(body[0])

    def test_concurrent_demand_and_safety_lifecycle(self):
        def consider(q):
            with self.connect() as db:
                return self.service.consider(db, q, [])[1]
        with ThreadPoolExecutor(6) as pool:
            tickets = list(filter(None, pool.map(consider, ['ocean currents','  OCEAN   currents ']*3)))
        self.assertEqual(len(tickets), 1)
        self.service.discover(*tickets[0])
        self.assertEqual(len(self.calls), 1)
        with patch.object(self.service, 'start'):
            self.assertEqual(self.search()['discovery'], 'discovering')
            self.assertFalse(self.search()['results'])
            self.assertTrue(run_one(self.connect, lambda *_: (parse(page()), 2)))
            first = self.search()
            self.assertEqual(len(first['results']), 1)
            self.assertEqual(first['discovery'], 'partial')
            self.assertTrue(first['partial'])
            self.assertEqual(first['results'][0]['playback_policy'], 'source_page_only')
            self.assertEqual(self.search(kind='suggest')['results'][0]['url'], URL)
            with self.connect() as db:
                self.assertEqual(coverage(db)['general'], 1)
                db.execute('UPDATE mobster_video_crawl_source SET editorial_ratings=false')
                self.assertEqual(coverage(db)['general'], 0)
            self.assertFalse(self.search()['results'])
            with self.connect() as db:
                db.execute('UPDATE mobster_video_crawl_source SET editorial_ratings=true')
                db.execute("UPDATE mobster_video_search_document SET title='Changed'")
                self.assertEqual(coverage(db)['general'], 0)

    def test_watch_queue_preserves_ranked_candidate_limit(self):
        urls = [ORIGIN+'/watch/'+str(i) for i in range(100, 130)]
        urls.reverse()
        with self.connect() as db:
            self.assertEqual(enqueue(db, [URL+'?token=x', urls[0], *urls], 2), 24)
            actual = {url for url, in db.execute("SELECT watch_url FROM mobster_video_watch_job")}
            self.assertEqual(actual, set(urls[:24]))

    def test_crash_recovery_fencing_backoff_and_withdrawal(self):
        with self.connect() as db:
            self.assertEqual(enqueue(db, [URL,URL,'https://other.example.org/watch/1'], 2), 1)
            old = claim(db)
        with self.connect() as db:
            self.assertIsNone(claim(db))
            db.execute("UPDATE mobster_video_watch_job SET lease_until=now()-interval '1 minute'")
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()")
            new = claim(db)
            self.assertFalse(finish(db, old, parse(page()), 2))
            self.assertTrue(finish(db, new, parse(page()), 2))
            self.assertEqual(coverage(db)['general'], 1)
        with self.connect() as db:
            db.execute('UPDATE mobster_video_watch_job SET priority=2,due=now() WHERE watch_url=%s',(URL,))
            db.execute('UPDATE mobster_video_crawl_source SET watch_after=now()')
            self.assertTrue(finish(db, claim(db), None, 2))
            self.assertEqual(coverage(db)['general'], 0)
            db.execute('UPDATE mobster_video_crawl_source SET watch_after=now()')
            self.assertTrue(finish(db, claim(db), None, 2, failed=True))
            self.assertEqual(db.execute("""SELECT failures,due>=now()+interval '120 seconds'
                FROM mobster_video_watch_job WHERE outcome='retry'""").fetchone(),(1,True))

    def test_private_input_does_not_create_a_demand_or_provider_call(self):
        with patch.object(self.service, 'start'):
            self.assertEqual(self.search('my patient record')['discovery'], 'limited')
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_demand').fetchone(), (0,))
        self.assertFalse(self.calls)

    def test_rating_required_and_stale_review_revoked(self):
        with self.connect() as db:
            enqueue(db, [URL], 2)
            finish(db, claim(db), parse(page()), 2)
            self.assertEqual(coverage(db)['general'], 1)
            db.execute('UPDATE mobster_video_watch_job SET priority=2,due=now() WHERE watch_url=%s',(URL,))
            db.execute('UPDATE mobster_video_crawl_source SET watch_after=now()')
            finish(db, claim(db), parse(page(contentRating=None)), 2)
            self.assertEqual(coverage(db)['unknown'], 1)
            self.assertEqual(coverage(db)['general'], 0)

    def test_retained_titles_share_slots_without_advancing_publisher_or_job_waits(self):
        ready = 'https://ready.example.org'
        delayed = 'https://later.example.org'
        page_url = ready+'/watch/current'
        retry = delayed+'/watch/retry'
        pages = [(ORIGIN, ORIGIN+'/watch/'+str(n)) for n in range(40)]
        pages.extend([(ready, page_url), (delayed, retry)])
        with self.connect() as db:
            register(db, ready, watch=True)
            register(db, delayed, watch=True)
            import_documents(db, [(identity(url), url, origin, origin[8:], 'Ocean currents',
                                   origin+'/picture.jpg', 180, None, None, None)
                                  for origin, url in pages])
            db.execute("""UPDATE mobster_video_search_document SET observed_at=now()-interval '1 hour'
                          WHERE watch_url=%s""", (page_url,))
            after = db.execute("""UPDATE mobster_video_crawl_source SET watch_after=now()+interval '90 seconds'
                                 WHERE origin=%s RETURNING watch_after""", (ORIGIN,)).fetchone()
            due = db.execute("""INSERT INTO mobster_video_watch_job(watch_url,origin,due,outcome)
                                VALUES (%s,%s,now()+interval '1 day','retry') RETURNING due""",
                             (retry, delayed)).fetchone()
            ticket = self.service.consider(db, 'ocean currents', [])[1]
        self.service.prioritize(*ticket)
        with self.connect() as db:
            picked = db.execute("""SELECT j.origin,count(*) FROM mobster_video_validation v
                JOIN mobster_video_watch_job j USING(watch_url)
                WHERE v.fingerprint=%s GROUP BY j.origin""", (ticket[0],)).fetchall()
            self.assertEqual(dict(picked), {ORIGIN: 23, ready: 1})
            self.assertEqual(claim(db)[0], page_url)
            self.assertIsNone(claim(db))
            self.assertEqual(db.execute("SELECT watch_after FROM mobster_video_crawl_source WHERE origin=%s",
                                        (ORIGIN,)).fetchone(), after)
            self.assertEqual(db.execute("SELECT due FROM mobster_video_watch_job WHERE watch_url=%s",
                                        (retry,)).fetchone(), due)
            self.assertEqual(coverage(db)['general'], 0)

    def test_available_retained_title_precedes_a_full_batch_of_busy_publishers(self):
        origins = ['https://host%d.example.org' % i for i in range(25)]
        with self.connect() as db:
            for origin in origins:
                register(db, origin, watch=True)
            db.execute("""UPDATE mobster_video_crawl_source SET lease_token=gen_random_uuid(),
                          lease_until=now()+interval '1 minute' WHERE origin=ANY(%s)""", (origins,))
            import_documents(db, [(identity(o+'/watch/1'), o+'/watch/1', o, o[8:], 'Ocean currents',
                                   o+'/picture.jpg', 180, None, None, None) for o in origins+[ORIGIN]])
            db.execute("""UPDATE mobster_video_search_document SET observed_at=now()-interval '1 hour'
                          WHERE watch_url=%s""", (URL,))
            ticket = self.service.consider(db, 'ocean currents', [])[1]
        self.service.prioritize(*ticket)
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_validation").fetchone(), (24,))
            self.assertEqual(claim(db)[0], URL)
            self.assertIsNone(claim(db))

    def test_existing_unreviewed_document_is_prioritized_even_during_outage(self):
        with self.connect() as db:
            register(db, ORIGIN, watch=True, ratings=True)
            import_documents(db, [(identity(URL), URL, ORIGIN, 'media.example.org',
                                   'Ocean currents', ORIGIN+'/picture.jpg', 180, None, None, None)])
        self.service.sources = ()
        with patch.object(self.service, 'start'):
            self.assertEqual(self.search()['discovery'], 'discovering')
            self.service.workers.shutdown(wait=True)
            with self.connect() as db:
                self.assertEqual(db.execute('SELECT priority FROM mobster_video_watch_job').fetchone(), (2,))
            self.assertTrue(run_one(self.connect, lambda *_: (parse(page()), 2)))
            self.assertEqual([r['url'] for r in self.search()['results']], [URL])

    def test_operator_block_wins_and_suggestions_do_not_launch(self):
        with patch.object(self.service, 'dispatch') as dispatch:
            self.search(kind='suggest')
            dispatch.assert_not_called()
        with self.connect() as db:
            enqueue(db, [URL], 2)
            finish(db, claim(db), parse(page()), 2)
            key, stamp = db.execute("SELECT canonical_key,observed_at FROM mobster_video_search_document").fetchone()
            apply_reviews(db, [dict(canonical_key=key,observed_at=stamp.isoformat(),classification='blocked')],
                          source='test')
            db.execute('UPDATE mobster_video_watch_job SET priority=2,due=now() WHERE watch_url=%s',(URL,))
            db.execute('UPDATE mobster_video_crawl_source SET watch_after=now()')
            finish(db, claim(db), parse(page(name='Ocean currents edited')), 2)
            self.assertEqual(coverage(db)['general'], 0)
            self.assertEqual(db.execute("SELECT classification FROM mobster_video_search_safety_review").fetchone(),('blocked',))
