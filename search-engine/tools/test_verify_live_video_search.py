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

    def test_duplicate_and_nonvideo_rejected(self):
        for rows in ([VIDEO, VIDEO], [{**VIDEO, 'content_type': 'article'}], [{**VIDEO, 'video_id': None}]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.probe([{'results': rows, 'discovery': 'complete'}])


if __name__ == '__main__':
    unittest.main()
