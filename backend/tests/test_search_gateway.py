import json
import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.search_gateway import SearchGateway, parse_search, validate_response


class SearchGatewayTests(unittest.TestCase):
    def test_recent_links_missing_a_subject_do_not_stop_discovery(self):
        from backend.mobster.video_search import row
        service = MagicMock()
        service.progress.return_value = ('discovering', 10)
        service.recent_keys.return_value = ('live',)
        gateway = SearchGateway(None, enabled=True, public_index=True,
            discovery=service, cursor_secret=b'x'*32, index_connection_factory=MagicMock())
        def refresh():
            return json.loads(gateway({'PATH_INFO':'/search', 'REQUEST_METHOD':'GET',
                'QUERY_STRING':'q=porto+street+food&kind=refresh'}, MagicMock())[0])
        other = row('Street food in Lima','https://example.org/watch/one',provider='verified')
        good = row('Street food','https://example.org/watch/two',provider='verified')
        good['_publisher_description'] = 'A walk through Porto'
        with patch('backend.mobster.video_index.search_index', return_value=([],False)), \
             patch('backend.mobster.video_index.verified_discoveries', side_effect=[[other],[other,good]]):
            first = refresh()
            self.assertEqual((first['results'],first['recheck_after_seconds']), ([],10))
            self.assertEqual([r['url'] for r in refresh()['results']], [good['url']])
        service.dispatch.assert_not_called()

    def test_fresh_video_can_displace_full_cache_without_losing_a_result(self):
        from urllib.parse import urlencode
        from backend.mobster.video_search import row
        service = MagicMock()
        service.consider.return_value = ('discovering', ('ticket',))
        service.recent_keys.return_value = ('live',)
        gateway = SearchGateway(None, enabled=True, public_index=True,
            discovery=service, cursor_secret=b'x'*32, index_connection_factory=MagicMock())
        def request(**options):
            response = gateway({'PATH_INFO':'/search', 'REQUEST_METHOD':'GET',
                'QUERY_STRING':urlencode(dict(q='ocean',limit=1,**options))}, MagicMock())
            return json.loads(response[0])
        fresh = row('Ocean', 'https://new.example.org/watch/current', provider='verified')
        old = row('Ocean lesson','https://old.example.org/watch/old',provider='verified')
        with patch('backend.mobster.video_index.search_index',return_value=([old],False)), \
             patch('backend.mobster.video_index.verified_discoveries',return_value=[fresh]) as recall:
            one = request()
            self.assertEqual([r['title'] for r in one['results']], ['Ocean'])
            self.assertTrue(one['has_more'])
            two = request(page=1,cursor=one['next_cursor'])
            self.assertEqual([r['title'] for r in two['results']], ['Ocean lesson'])
            self.assertFalse(two['has_more'])
            service.dispatch.assert_called_once()
            recall.assert_called_once()

    def test_cache_and_live_recall_fail_independently(self):
        from backend.mobster.video_search import row
        service = MagicMock()
        service.consider.return_value = ('discovering', ('ticket',))
        service.recent_keys.return_value = ('live',)
        gateway = SearchGateway(None, enabled=True, public_index=True,
            discovery=service, cursor_secret=b'x'*32, index_connection_factory=MagicMock())
        def request():
            return json.loads(gateway({'PATH_INFO':'/search', 'REQUEST_METHOD':'GET',
                'QUERY_STRING':'q=ocean'}, MagicMock())[0])
        verified = row('Ocean','https://new.example.org/watch/1',provider='verified')
        with patch('backend.mobster.video_index.search_index', side_effect=TimeoutError), \
             patch('backend.mobster.video_index.verified_discoveries', return_value=[verified]):
            self.assertEqual(request()['results'][0]['title'], 'Ocean')
        service.consider.side_effect = TimeoutError
        with patch('backend.mobster.video_index.search_index', return_value=([verified], False)), \
             patch('backend.mobster.video_index.verified_discoveries', side_effect=TimeoutError):
            fallback = request()
            self.assertEqual(fallback['results'][0]['title'], 'Ocean')
            self.assertEqual(fallback['discovery'], 'unavailable')

    def test_bounds_and_no_upstream_parameter(self):
        for query in ("q=x&url=https://example.com","q=x&q=y","q=x&page=101","q=x&limit=21","q="):
            with self.assertRaises(ValueError):
                parse_search(query)

    def test_disabled_route_fails_closed(self):
        gateway = SearchGateway(MagicMock())
        gateway.opener = MagicMock()
        start = MagicMock()
        gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET","QUERY_STRING":"q=hello"},start)
        self.assertEqual(start.call_args.args[0],"503 Service Unavailable")
        gateway.opener.open.assert_not_called()

    def test_only_fixed_loopback_upstream_and_no_credentials(self):
        gateway = SearchGateway(MagicMock(),enabled=True)
        gateway.opener = MagicMock()
        response = gateway.opener.open.return_value.__enter__.return_value
        response.read.return_value = b'{"query":"hello","page":0,"has_more":false,"results":[]}'
        start = MagicMock()
        body = gateway({"PATH_INFO":"/search","REQUEST_METHOD":"GET","QUERY_STRING":"q=hello&limit=1",
                        "HTTP_AUTHORIZATION":"Bearer secret"},start)
        request = gateway.opener.open.call_args.args[0]
        self.assertTrue(request.full_url.startswith("http://127.0.0.1:8787/v1/search?"))
        self.assertIsNone(request.get_header("Authorization"))
        self.assertEqual(start.call_args.args[0],"200 OK")
        self.assertEqual(json.loads(body[0])["results"],[])

    def test_invalid_response_cannot_be_success(self):
        for raw in (b'{}',b'{"query":"hello","page":0,"has_more":false,"results":[{"url":"file:///etc/passwd"}]}'):
            with self.assertRaises(ValueError):
                validate_response(raw,parse_search("q=hello"))

    def test_other_api_routes_are_untouched(self):
        app = MagicMock()
        gateway = SearchGateway(app)
        env = {"PATH_INFO":"/me/profile"}
        start = MagicMock()
        gateway(env,start)
        app.assert_called_once_with(env,start)


class HomeMaintenanceTests(unittest.TestCase):
    def setUp(self):
        from backend.mobster.http_api import FeedHttpApi
        from backend.tests.test_http_api import FakeConnection, FakeRepository
        self.db = FakeConnection()
        app = FeedHttpApi(lambda: self.db, b'x'*32, lambda _: None,
                          repository_factory=FakeRepository)
        self.discovery = MagicMock()
        self.api = SearchGateway(app, enabled=True, public_index=True,
                                 discovery=self.discovery)

    def feed(self, query='', **extra):
        self.status = MagicMock()
        return self.api({'PATH_INFO':'/feed', 'REQUEST_METHOD':'GET',
                         'QUERY_STRING':query, **extra}, self.status)

    def test_default_home_starts_only_after_delivery_and_passes_nothing(self):
        response = iter(self.feed(HTTP_X_FEED_SESSION='private-token'))
        self.assertEqual(json.loads(next(response))['feedSessionToken'], 'private-token')
        self.assertTrue(self.db.closed)
        self.discovery.start.assert_not_called()
        self.assertEqual(list(response), [])
        self.discovery.start.assert_called_once_with()
        self.discovery.dispatch.assert_not_called()
        self.discovery.schedule_maintenance.assert_not_called()

    def test_failed_disabled_other_or_aborted_responses_stay_idle(self):
        for query in ('surface=music&q=private', 'surface=shorts', 'surface=home&limit=0',
                      'surface=home&surface=music', 'creatorId=11111111-1111-4111-8111-111111111111'):
            list(self.feed(query))
        list(self.feed(HTTP_AUTHORIZATION='Bearer invalid'))
        list(self.feed(REQUEST_METHOD='POST'))
        list(self.feed(PATH_INFO='/topics'))
        response = iter(self.feed('surface=home'))
        next(response)
        close = getattr(response, 'close', None)
        if close:
            close()
        self.api.enabled = False
        list(self.feed())
        self.discovery.start.assert_not_called()

    def test_worker_failure_never_changes_feed_or_logs_request_data(self):
        self.discovery.start.side_effect = RuntimeError('private-token')
        with self.assertLogs(level='WARNING') as logs:
            data = b''.join(self.feed('surface=home&limit=1', HTTP_X_FEED_SESSION='private-token'))
        self.assertEqual(self.status.call_args.args[0], '200 OK')
        self.assertEqual(json.loads(data)['items'], [])
        self.assertIn('RuntimeError', str(logs.output))
        self.assertNotIn('private-token', str(logs.output))
