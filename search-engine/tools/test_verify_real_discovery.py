"""Exercise discovery timing and URL accounting without publisher requests."""
import tempfile
import unittest

import psycopg
from verify_real_discovery import (delayed_slots, measure_cold, pending_slots,
                                   probe_reuse, warm_workload, web_yield)
from backend.mobster.migrations import apply_migrations
from backend.mobster.video_demand import Discovery, normalize_demand
from backend.mobster.video_frontier import enqueue
from backend.tests.native_postgres import NativePostgres, native_available


class UrlOverlapTests(unittest.TestCase):
    def test_delayed_read_uses_distinct_exact_urls_and_keeps_unknowns_separate(self):
        slots = {'a':'publisher_wait', 'b':'ready', 'c':'in_flight', 'd':'ready'}
        rows = [{'url':url, 'title':'Same title'} for url in ('a','a','b','e','d')]
        self.assertEqual(delayed_slots(slots,rows), {'publisher_wait':1,'ready':2,'not_pending':1})
        self.assertEqual(delayed_slots(slots,[]),{})

    def test_warm_probe_cannot_count_as_another_submission(self):
        checks = [{'query':'ocean currents'}, {'query':'series s01e06'}]
        probes = ['series s01e06','ＯＣＥＡＮ  currents','Glacier','  glacier ','earlier']
        self.assertEqual(list(warm_workload(checks,probes,previous='Earlier')),
                         [('ocean currents',checks[0]),('series s01e06',checks[1]),('Glacier',None)])

    def test_repeat_submissions_keep_their_own_cold_results(self):
        checks = [{'query':'glacier','results':[]},{'query':'glacier','results':['one']}]
        self.assertEqual(list(warm_workload(checks,['glacier'])),
                         [('glacier',checks[0]),('glacier',checks[1])])

    def test_reuse_counts_each_distinct_url_once_across_unseen_queries(self):
        probes = [{'one','two'},{'two','three'},set()]
        self.assertEqual(probe_reuse(probes, {'one','two'}, {'seen','two'}),
                         dict(queries=3, nonempty=2, urls=3, outside_inputs=1, previously_served=1))
        self.assertEqual(probe_reuse([],set(),set())['urls'],0)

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


@unittest.skipUnless(native_available(), 'requires disposable native PostgreSQL')
class PendingSlotTests(unittest.TestCase):
    def test_snapshot_excludes_other_demands_and_expired_links(self):
        with tempfile.TemporaryDirectory() as directory:
            pg = NativePostgres(directory)
            try:
                def connect():
                    return psycopg.connect(pg.get_uri())
                service = Discovery(connect,b'x'*32,[],public_index=True)
                self.addCleanup(service.close)
                with connect() as db:
                    apply_migrations(db)
                    key = service.consider(db,'ocean currents',[])[1][0]
                    other = service.consider(db,'city lights',[])[1][0]
                    hosts = [f'https://site{i}.example.org' for i in range(6)]
                    urls = [host+'/watch/one' for host in hosts]
                    for host in hosts:
                        db.execute("""INSERT INTO mobster_video_crawl_source
                            (origin,enabled,watch_allowed) VALUES (%s,true,true)""",(host,))
                    self.assertEqual(enqueue(db,urls[:5],2,key),5)
                    self.assertEqual(enqueue(db,urls[5:],2,other),1)
                    db.execute("""UPDATE mobster_video_crawl_source
                        SET watch_after=now()+interval '1 minute' WHERE origin=%s""",(hosts[1],))
                    db.execute("""UPDATE mobster_video_watch_job SET lease_id=gen_random_uuid(),
                        lease_until=now()+interval '1 minute' WHERE origin=%s""",(hosts[2],))
                    db.execute("""UPDATE mobster_video_watch_job
                        SET due=now()+interval '1 minute' WHERE origin=%s""",(hosts[3],))
                    db.execute("UPDATE mobster_video_crawl_source SET enabled=false WHERE origin=%s",(hosts[4],))
                    slots = pending_slots(db,service._fingerprint(normalize_demand('Ｏcean  currents')))
                    self.assertEqual(slots,dict(zip(urls,('ready','publisher_wait','in_flight','job_wait','disabled'))))
                    db.execute("""UPDATE mobster_video_demand SET expires_at=now()-interval '1 second'
                        WHERE fingerprint=%s""",(key,))
                    self.assertFalse(pending_slots(db,key))
            finally:
                pg.cleanup()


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
