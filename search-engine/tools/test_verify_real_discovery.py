"""Exercise discovery timing and URL accounting without network or DB."""
import unittest

from verify_real_discovery import delayed_slots, measure_cold, probe_reuse, web_yield


class UrlOverlapTests(unittest.TestCase):
    def test_delayed_read_uses_distinct_exact_urls_and_keeps_unknowns_separate(self):
        slots = {'a':'publisher_wait', 'b':'ready', 'c':'in_flight', 'd':'ready'}
        rows = [{'url':url, 'title':'Same title'} for url in ('a','a','b','e','d')]
        self.assertEqual(delayed_slots(slots,rows), {'publisher_wait':1,'ready':2,'not_pending':1})
        self.assertEqual(delayed_slots(slots,[]),{})

    def test_reuse_excludes_submissions_and_coalesces_spelling_equivalents(self):
        probes = [('ＯＣＥＡＮ currents',{'seen'}), ('Glacier',{'one','two'}),
                  ('  glacier ',{'one'}), ('Glaciers',{'two','three'}), ('शून्य',set())]
        self.assertEqual(probe_reuse(['ocean  currents'], probes, {'one','two'}, {'seen','two'}),
                         dict(queries=3, nonempty=2, urls=3, outside_inputs=1, previously_served=1))
        self.assertEqual(probe_reuse(['glacier'],[('GLACIER',{'two'})],set(),set())['urls'],0)

    def test_distinguishes_input_jobs_public_and_served_without_exposing_urls(self):
        host = 'https://media.example.org'
        direct, missing = host+'/watch/one', host+'/video/two'
        opaque, landing = host+'/programs/series', host+'/articles/from-a-page'
        metadata, child = 'https://www.youtube.com/watch?v=abcdefghijk', host+'/watch/child'
        hints = {direct, missing, opaque, landing, metadata}
        result = web_yield(hints, {direct, opaque, landing, metadata, child},
                           {direct, metadata, child}, {direct}, {child, metadata})
        self.assertEqual(result['direct'], dict(urls=2, queued=1, public=1, by_25s=1, delayed=0))
        self.assertEqual(result['metadata'], dict(urls=1, queued=1, public=1, by_25s=0, delayed=1))
        self.assertEqual(result['outside_inputs'], result['metadata'])
        self.assertEqual(result['landing'], dict(urls=1, queued=1, public=0, by_25s=0, delayed=0))
        self.assertEqual(result['opaque'], result['landing'])
        self.assertNotIn('https', repr(result))

    def test_withdrawal_does_not_erase_previous_delivery(self):
        url = 'https://media.example.org/watch/1'
        result = web_yield(set(), {url}, set(), {url}, set())
        self.assertEqual(result['outside_inputs'], dict(urls=1, queued=1, public=0, by_25s=1, delayed=0))
        self.assertEqual(sum(info['urls'] for info in result.values()), 1)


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
