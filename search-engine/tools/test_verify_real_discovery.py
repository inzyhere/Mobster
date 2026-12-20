"""Exercise only the real-discovery measurement clock. No network or DB."""
import unittest

from verify_real_discovery import measure_cold


class ColdWindowTests(unittest.TestCase):
    def measure(self, times, *, hits=(), combined=False, state='discovering'):
        sent = []
        now = [0.]
        def request(query, *, refresh=False):
            index = len(sent)
            sent.append(refresh)
            now[0] += times[index]
            return {'results':[{'video_id':str(index)}] if index in hits else [],
                    'discovery':state}
        def sleep(seconds):
            now[0] += seconds
        measured = measure_cold(request, 'topic', 0., combined=combined,
                                clock=lambda:now[0], sleeper=sleep)
        self.assertEqual(sent,[False]+[True]*(len(sent)-1))
        return measured

    def test_first_and_ordinary_refresh(self):
        self.assertEqual(self.measure([1], hits={0}).hit_seconds, 1)
        result=self.measure([1,2], hits={1})
        self.assertEqual((result.hit_seconds,result.polls,result.first_ids),(5,1,{'1'}))

    def test_late_completion_is_excluded_even_when_the_poll_started_in_time(self):
        result=self.measure([22,2], hits={1})
        self.assertIsNone(result.hit_seconds)
        self.assertEqual(result.response['results'],[])
        self.assertEqual(result.late_count,1)
        first=self.measure([26], hits={0})
        self.assertEqual(first.late_count,1)
        self.assertFalse(first.response['results'])

    def test_never_start_a_poll_after_deadline_or_reopen_limited_work(self):
        self.assertEqual(self.measure([23.1]).polls,0)
        self.assertEqual(self.measure([1],state='limited').polls,0)

    def test_combined_preserves_the_last_on_time_observation(self):
        result=self.measure([1,23],hits={0,1},combined=True)
        self.assertEqual(result.hit_seconds,1)
        self.assertEqual(result.response['results'],[{'video_id':'0'}])
        self.assertEqual(result.late_count,1)
