import io
import json
import unittest

from verify_live_video_search import progressive_probe

BASE = 'https://api.example.org'
QUERY = 'ocean currents'
VIDEO = {'title': 'Ocean currents', 'url': 'https://media.example.org/watch/1',
         'content_type': 'video', 'playback_policy': 'source_page_only', 'video_id': 'one'}


class ProgressiveProbeTests(unittest.TestCase):
    def probe(self, responses, wait=30):
        elapsed = [0]
        calls = []
        def opener(request, timeout):
            calls.append(request.full_url)
            return io.BytesIO(json.dumps({'query': QUERY, **responses.pop(0)}).encode())
        result = progressive_probe(BASE, QUERY, wait_seconds=wait, opener=opener,
                                   clock=lambda: elapsed[0], sleeper=lambda n: elapsed.__setitem__(0, elapsed[0]+n))
        return result, calls

    def test_pending_then_results(self):
        result, calls = self.probe([{'results': [], 'discovery': 'discovering'},
                                    {'results': [VIDEO], 'discovery': 'partial'}])
        self.assertTrue(result['passed'])
        self.assertEqual(result['attempts'], 2)
        self.assertEqual(result['phase'], 'poll')
        self.assertEqual(result['titles'], ['Ocean currents'])
        self.assertEqual(len(set(calls)), 1)

    def test_limited_stops_immediately(self):
        result, calls = self.probe([{'results': [], 'discovery': 'limited'}])
        self.assertFalse(result['passed'])
        self.assertEqual(len(calls), 1)

    def test_read_only_poll_and_single_delayed_check_keep_first_response_separate(self):
        result, calls = self.probe([
            {'results': [], 'discovery': 'discovering', 'recheck_after_seconds': None},
            {'results': [], 'discovery': 'partial', 'recheck_after_seconds': 15},
            {'results': [VIDEO], 'discovery': 'partial', 'recheck_after_seconds': None}])
        self.assertIn('kind=video', calls[0])
        self.assertEqual(len(calls), 3)
        self.assertTrue(all('kind=refresh' in url for url in calls[1:]))
        self.assertEqual(result['first_response_results'], 0)
        self.assertEqual(result['elapsed_ms'], 18000)
        self.assertTrue(result['deferred_read'])
        self.assertEqual(result['phase'], 'deferred')
        self.assertTrue(result['passed'])

    def test_refresh_cannot_extend_probe_budget_or_restart_submission(self):
        result, calls = self.probe([
            {'results': [], 'discovery': 'discovering', 'recheck_after_seconds': None},
            {'results': [], 'discovery': 'partial', 'recheck_after_seconds': 95},
            {'results': [], 'discovery': 'partial'},
            {'results': [], 'discovery': 'limited'}], wait=10)
        self.assertFalse(result['deferred_read'])
        self.assertTrue(all('kind=refresh' in url for url in calls[1:]))
        self.assertLessEqual(result['elapsed_ms'], 10000)

    def test_polling_budget(self):
        result, calls = self.probe([{'results': [], 'discovery': 'discovering'}]*4, wait=5)
        self.assertFalse(result['passed'])
        self.assertEqual(len(calls), 2)
        self.assertLessEqual(result['elapsed_ms'], 5000)

    def test_duplicate_url_even_with_different_id_and_tracking(self):
        duplicate = {**VIDEO, 'url': VIDEO['url']+'?utm_source=feed', 'video_id': 'two'}
        with self.assertRaisesRegex(ValueError, 'duplicate'):
            self.probe([{'results': [VIDEO, duplicate]}])

    def test_rejects_non_public_result_and_reports_distinct_publishers(self):
        for bad in ('https://media.example.org/news/1', 'https://media.example.org/playlist/1',
                    'https://localhost/1', 'https://127.0.0.1/1',
                    'https://user@example.org/a', 'https://media.example.org:99999/watch/1'):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.probe([{'results': [{**VIDEO,'url':bad}]}])
        same = {**VIDEO,'url':'https://www.media.example.org/watch/2','video_id':'two'}
        other = {**VIDEO,'url':'https://second.example.org/watch/2','video_id':'three'}
        result, _ = self.probe([{'results': [VIDEO, same, other]}])
        self.assertEqual(result['domains'], ['media.example.org','second.example.org'])
        self.assertEqual(result['phase'], 'first')
        self.assertFalse(result['relevance_judged'])

    def test_gateway_response_contract_without_network(self):
        from unittest.mock import MagicMock
        from urllib.parse import urlsplit
        from mobster.search_gateway import SearchGateway
        gateway = SearchGateway(None, enabled=True)
        gateway.opener = MagicMock()
        response = gateway.opener.open.return_value.__enter__.return_value
        response.read.return_value = json.dumps({
            'query': QUERY, 'page': 0, 'has_more': False,
            'results': [{**VIDEO, 'duration': '90'}]
        }).encode()
        def opener(request, timeout):
            url = urlsplit(request.full_url)
            self.assertEqual(url.path, '/v1/search')
            body = gateway({'PATH_INFO': '/search', 'REQUEST_METHOD': 'GET',
                            'QUERY_STRING': url.query},
                           lambda status, headers: self.assertEqual(status, '200 OK'))
            return io.BytesIO(b''.join(body))
        result = progressive_probe(BASE, QUERY, opener=opener)
        self.assertEqual(result['titles'], [VIDEO['title']])
        self.assertEqual(result['phase'], 'first')
        self.assertEqual(gateway.opener.open.call_count, 1)

    def test_scheduler_overrun_never_issues_another_request(self):
        for response,wait in (({'results':[],'discovery':'discovering'},5),
                              ({'results':[],'discovery':'partial','recheck_after_seconds':10},15)):
            with self.subTest(response=response):
                elapsed = [0]
                calls = []
                def opener(request, timeout):
                    calls.append(request.full_url)
                    return io.BytesIO(json.dumps({'query':QUERY,**response}).encode())
                def late_wake(seconds):
                    elapsed[0] = wait+1
                result = progressive_probe(BASE,QUERY,wait_seconds=wait,opener=opener,
                    clock=lambda:elapsed[0],sleeper=late_wake)
                self.assertEqual(len(calls),1)
                self.assertEqual(result['attempts'],1)
                self.assertEqual(result['first_response_ms'],0)
                self.assertFalse(result['deferred_read'])
                self.assertEqual(result['phase'],'empty')
                self.assertFalse(result['passed'])

    def test_partial_page_with_more_results_cannot_trigger_a_deferred_read(self):
        result,calls=self.probe([{'results':[], 'discovery':'partial',
                                  'has_more':True, 'recheck_after_seconds':10},
                                 {'results':[VIDEO]}])
        self.assertEqual(len(calls),1)
        self.assertFalse(result['deferred_read'])
        self.assertFalse(result['passed'])

    def test_late_network_completion_never_counts_within_budget(self):
        elapsed = [0]
        def opener(request, timeout):
            elapsed[0] += timeout + 1
            return io.BytesIO(json.dumps({'query':QUERY,'results':[VIDEO]}).encode())
        result = progressive_probe(BASE, QUERY, wait_seconds=5, opener=opener,
                                   clock=lambda:elapsed[0])
        self.assertEqual(result['results'], 1)
        self.assertEqual(result['phase'], 'late')
        self.assertFalse(result['passed'])

    def test_duplicate_and_nonvideo_rejected(self):
        for rows in ([VIDEO, VIDEO], [{**VIDEO, 'content_type': 'article'}], [{**VIDEO, 'video_id': None}]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.probe([{'results': rows, 'discovery': 'complete'}])


if __name__ == '__main__':
    unittest.main()
