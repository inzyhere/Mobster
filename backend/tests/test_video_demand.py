"""No external calls. Use pgserver or a disposable native PostgreSQL cluster."""
import json
from concurrent.futures import Future, ThreadPoolExecutor, wait
import os
import tempfile
import threading
import time
import unittest
from unittest.mock import patch
from urllib.parse import urlencode

from backend.mobster.migrations import apply_migrations, migration_status
from backend.mobster.search_gateway import SearchGateway
from backend.mobster.video_demand import Discovery, insufficient
from backend.mobster.video_crawl_runner import register
from backend.mobster.video_index import import_documents
from backend.mobster.video_discovery_providers import keyword, providers, Provider, public_words, lookup_phrase
from backend.mobster.video_frontier import enqueue, claim, finish, run_one
from backend.mobster.video_safety_review import apply_reviews, coverage
from backend.mobster.video_search import identity, rank, row
from backend.mobster.video_watch import WatchPage, target, observe

from backend.tests.native_postgres import NativePostgres, native_available

try:
    import psycopg
except ImportError:
    psycopg = None
try:
    import pgserver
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
    def test_recent_discovery_is_bounded_scoped_and_expires(self):
        service = Discovery(None, b'x'*32, sources=(), public_index=True)
        self.addCleanup(service.close)
        hit = row('A title from a search engine', URL, provider='candidate')
        with patch('backend.mobster.video_demand.time.monotonic', return_value=10) as clock:
            service.remember(service._fingerprint('ocean currents'), [hit, hit])
            self.assertEqual(service.recent_keys('  Ocean  CURRENTS  '), (identity(URL),))
            self.assertFalse(service.recent_keys('ocean tides'))
            self.assertNotIn(hit['title'], repr(service._recent))
            self.assertNotIn('ocean currents', repr(service._recent))
            clock.return_value = 131
            self.assertFalse(service.recent_keys('ocean currents'))
            for n in range(150):
                service.remember(service._fingerprint(str(n)), [hit])
            self.assertLessEqual(len(service._recent), 128)

    def test_searxng_opt_in_and_fail_closed(self):
        from backend.mobster import video_metasearch as meta
        defaults = ['sepia', 'archive']
        with patch.dict(os.environ, {}, clear=True), patch.object(meta, 'installed', return_value=True):
            self.assertEqual([p.name for p in providers(public_index=True)], defaults)
            os.environ['MOBSTER_FREE_URL_DISCOVERY'] = 'searxng'
            self.assertEqual([p.name for p in providers()], defaults)
            with patch.object(meta, 'installed', return_value=False):
                self.assertEqual([p.name for p in providers(public_index=True)], defaults)
            os.environ['MOBSTER_WEB_STRICT_ADMISSION'] = 'true'
            self.assertEqual([p.name for p in providers(public_index=True)], defaults)
        with patch.object(meta.subprocess, 'Popen', side_effect=TimeoutError) as run:
            self.assertEqual(meta.videos('my email address'), [])
            run.assert_not_called()
            for _ in range(2):
                with self.assertRaises(TimeoutError):
                    meta.videos('ocean currents')
            self.assertEqual(run.call_count, 2)

    def test_searxng_warms_without_a_query_and_discards_late_replies(self):
        from backend.mobster import video_metasearch as meta
        from unittest.mock import MagicMock, call
        first, second = MagicMock(), MagicMock()
        for child in (first, second):
            child.poll.return_value = None
            child.stdin.write.side_effect = len
        self.addCleanup(meta.close)
        with patch.object(meta.subprocess, 'Popen', side_effect=[first, second]) as launch, \
             patch.object(meta, '_reply', side_effect=[b'[]', TimeoutError, b'[]']):
            meta.warm()
            meta.warm()
            first.stdin.write.assert_not_called()
            self.assertEqual(meta.videos('Ocean currents'), [])
            with self.assertRaises(TimeoutError):
                meta.videos('volcanoes')
            first.kill.assert_called_once()
            self.assertEqual(first.stdin.write.call_args_list,
                             [call(b'ocean currents\n'), call(b'volcanoes\n')])
            self.assertEqual(meta.videos('mountain trails'), [])
            second.stdin.write.assert_called_once_with(b'mountain trails\n')
            self.assertEqual(launch.call_count, 2)

    def test_searxng_pipe_has_a_single_bounded_reply(self):
        from backend.mobster import video_metasearch as meta
        read_fd, write_fd = os.pipe()
        with os.fdopen(read_fd, 'rb', buffering=0) as reader, os.fdopen(write_fd, 'wb', buffering=0) as writer:
            writer.write(b'[]\n')
            self.assertEqual(meta._reply(reader, time.monotonic()+1), b'[]')
            writer.write(b'[]\n[]\n')
            with self.assertRaises(ValueError):
                meta._reply(reader, time.monotonic()+1)
            writer.write(b'[')
            with self.assertRaises(TimeoutError):
                meta._reply(reader, time.monotonic()+0.05)

    def test_searxng_only_clean_video_links(self):
        from backend.mobster import video_metasearch as meta
        url = 'https://www.dailymotion.com/video/x42yxv7'
        items = [['dailymotion', value, 'Interview'] for value in (
            url, url, url+'?token=hidden', url+'#comment', url.replace('https:', 'http:'),
            url.replace('com/', 'com.evil.org/'), url.replace('/video/', '/playlist/'),
            'https://127.0.0.1/video/x42yxv7', None)]
        items.extend([['unknown', url, 'Interview'], ['sepiasearch', url, 'Interview'],
                      ['sepiasearch', ORIGIN+'/videos/watch/not-a-uuid', 'Interview']])
        hits = meta.parse_leads(json.dumps(items).encode())
        self.assertEqual([h['url'] for h in hits], [url])
        for payload in (b' '*65537, b'{}', json.dumps(items*3).encode()):
            with self.assertRaises(ValueError):
                meta.parse_leads(payload)

    def test_searxng_pins_match_checkout(self):
        from pathlib import Path
        from backend.mobster import video_metasearch as meta
        if not meta.installed():
            self.skipTest('submodule not initialized')
        root = Path(__file__).resolve().parents[2]
        pins = (root/'search-engine/searxng/requirements.txt').read_text()
        self.assertTrue((root/'backend/requirements.txt').read_text().endswith(pins))

    def test_public_snippet_breaks_a_nomination_tie_without_becoming_evidence(self):
        from backend.mobster.video_discovery_providers import _hints
        from backend.mobster.video_demand import discovery_candidates
        query='how do oceans regulate climate'
        data=[{'url':ORIGIN+'/watch/a','title':'Oceans today','snippet':'popular video'},
              {'url':ORIGIN+'/watch/b','title':'Oceans explained','description':'Regulate climate by moving heat'},
              {'url':ORIGIN+'/watch/c','title':'Different topic','snippet':query}]
        hints=list(_hints(data,'url',public_web_pages=True,submitted=query))
        self.assertNotIn('moving heat',json.dumps(hints))
        self.assertNotIn('_hint_coverage',hints[-1])
        self.assertFalse(rank(query,hints))
        self.assertFalse(discovery_candidates(query,hints,expand=False))
        picked=discovery_candidates(query,hints,expand=True)
        self.assertEqual([r['url'] for r in picked],[data[1]['url'],data[0]['url']])
        self.assertNotIn('_hint_coverage',picked[0])
        self.assertNotIn('_publisher_description',picked[0])
        self.assertFalse(rank(query,picked))
        # Provider snippets cannot outrank a complete title.
        data.append({'url':ORIGIN+'/watch/d','title':'Oceans regulate climate'})
        rows=list(_hints(data,'url',public_web_pages=True,submitted=query))
        self.assertEqual(discovery_candidates(query,rows,expand=True)[0]['url'],data[-1]['url'])

    def test_ready_web_lookup_is_available_before_the_slowest_provider(self):
        from concurrent.futures import Future
        from backend.mobster.video_demand import ready_lookups
        fast, slow, catalogue = Future(), Future(), Future()
        catalogue.set_result([])
        fast.set_result([])
        stream = ready_lookups({slow:Provider('slow',None,5,web_hints=True),
                                catalogue:Provider('catalogue',None,5),
                                fast:Provider('fast',None,5,web_hints=True)},timeout=1)
        self.assertIs(next(stream),fast)
        self.assertIs(next(stream),catalogue)
        self.assertFalse(slow.done())
        slow.set_result([])
        self.assertEqual(list(stream),[slow])
        blocked = Future()
        self.assertEqual(list(ready_lookups({blocked:Provider('blocked',None,5)},0)),[])
        self.assertTrue(blocked.cancelled())

    def test_web_lookup_has_its_own_bounded_window_after_catalogue_expiry(self):
        from backend.mobster import video_demand as demand
        with patch.dict(os.environ, {'MOBSTER_FREE_URL_DISCOVERY':'freeserp'}, clear=True):
            inputs = {p.name: p for p in providers()}

        for arrival in (10.747, 12.5):
            with self.subTest(arrival=arrival):
                archive, web = Future(), Future()
                calls = []
                with patch.object(demand, 'time') as clock:
                    clock.monotonic.return_value = 0
                    def advance(pending, *, timeout, return_when):
                        end = clock.monotonic.return_value + timeout
                        calls.append(end)
                        if arrival <= end:
                            clock.monotonic.return_value = arrival
                            web.set_result([])
                            return {web}, pending - {web}
                        clock.monotonic.return_value = end
                        return set(), set(pending)
                    with patch.object(demand, 'wait', side_effect=advance):
                        completed = list(demand.ready_lookups({
                            archive: inputs['archive'], web: inputs['freeserp']}))
                self.assertEqual(calls, [8, 12])
                self.assertTrue(archive.cancelled())
                self.assertEqual(completed, [web] if arrival < 12 else [])
                self.assertEqual(web.cancelled(), arrival > 12)

    def test_failed_embedding_future_is_released_and_diagnostic_is_private(self):
        service=Discovery(None,b'x'*32,[])
        self.addCleanup(service.close)
        service.refresh_job=Future()
        service.refresh_job.set_exception(RuntimeError('sensitive request details'))
        def stop(delay):
            service.stopping.set()
            return False
        with patch.object(service,'scan'), patch.object(service.wake,'wait',side_effect=stop), self.assertLogs(level='WARNING') as logs:
            service.maintain()
        self.assertIsNone(service.refresh_job)
        self.assertIn('stage=refresh error=RuntimeError',str(logs.output))
        self.assertNotIn('sensitive request details',str(logs.output))

    def test_scheduled_wake_only_after_reservation(self):
        from contextlib import nullcontext
        db = object()
        service = Discovery(lambda: nullcontext(db), b'x'*32, [])
        self.addCleanup(service.close)
        with patch('backend.mobster.video_demand.reserve', side_effect=[False, True]) as reserve, \
             patch.object(service, 'start') as start:
            self.assertFalse(service.schedule_maintenance())
            self.assertFalse(service.wake.is_set())
            start.assert_not_called()
            self.assertTrue(service.schedule_maintenance())
            self.assertTrue(service.wake.is_set())
            start.assert_called_once_with()
            for call in reserve.call_args_list:
                self.assertIs(call.args[0], db)
                self.assertEqual(call.args[1].name, 'scheduled-video-maintenance')
                self.assertEqual(call.args[1].interval, 3600)
        service.stopping.set()
        with self.assertRaises(RuntimeError):
            service.schedule_maintenance()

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

    def test_repeated_external_navigation_keeps_room_for_new_publishers(self):
        from backend.mobster.video_watch import DiscoveryLanding
        from backend.mobster.video_frontier import landing_shortlist
        directory = ORIGIN+'/articles/lesson'
        repeated = [f'https://menu.example.org/watch/{i}' for i in range(8)]
        primary = 'https://science.example.org/watch/lesson'
        second = 'https://nature.example.org/video/sea'
        html = ''.join(f'<a href="{url}">More</a>' for url in repeated)
        html += ('<a rel="nofollow" href="https://denied.example.org/watch/1">Ocean currents</a>'
                 '<a href="https://invalid.example.org/watch/1?token=private">Ocean currents</a>'
                 f'<a href="{primary}">Ocean <b>currents</b></a>'
                 f'<a href="{second}">Reefs</a>'
                 '<a href="https://www.menu.example.org/watch/99">More</a>')

        def read(body):
            return observe(directory, ORIGIN, public_metadata=True, sleep=lambda _: None,
                           fetcher=lambda u,*a,**kw: b'User-agent: *' if u.endswith('robots.txt')
                           else body.encode())

        with self.assertRaises(DiscoveryLanding) as raised:
            read(html)
        links = raised.exception.links
        self.assertEqual(list(links), [*repeated[:6], primary, second])
        self.assertEqual(landing_shortlist(links, {'ocean','currents'}, set(), 6)[0], primary)
        self.assertIsNone(read(html+'<meta name="robots" content="nofollow">')[0])

    def test_distinct_external_publishers_keep_their_only_anchor(self):
        urls = [f'https://host{i}.example.org/watch/movie' for i in range(10)]
        parser = WatchPage(URL)
        parser.feed(''.join(f'<a href="{url}">More</a>' for url in urls))
        parser.close()
        self.assertEqual(list(parser.external_links),urls[:8])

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

    def test_self_player_needs_separate_public_video_evidence(self):
        content='https://cdn.example.org/clip.webm?sig=do-not-disclose'
        def read(**changes):
            parser=WatchPage(URL)
            parser.feed(page(embedUrl=URL, **changes))
            parser.close()
            return parser.observation(public_metadata=True)
        self.assertIsNone(parse(page(embedUrl=URL,contentUrl=content)))
        result=read(contentUrl=content)
        self.assertEqual(result.metadata_endpoint, URL)
        self.assertNotIn('do-not-disclose', repr(result))
        self.assertIsNone(result.rating)
        for invalid in (URL, None, [], 'https://127.0.0.1/clip.mp4',
                        ORIGIN+'/cover.jpg', 'http://example.org/clip.mp4', ORIGIN+'/watch/foo'):
            self.assertIsNone(read(contentUrl=invalid))
        for blocked in ({'regionsAllowed':['EU']}, {'requiresSubscription':True},
                        {'isAccessibleForFree':False}, {'potentialAction':{}},
                        {'url':ORIGIN+'/watch/other'}):
            self.assertIsNone(read(contentUrl=content, **blocked))

    def test_self_reference_can_use_matching_publisher_player_but_never_a_link_alone(self):
        meta='<meta property="og:title" content="Ocean currents">'
        player='<meta property="og:video" content="https://player.example.org/embed/1?sig=private">'
        native='<video src="/stream/1.webm"></video>'
        def read(extra, **changes):
            html=page(embedUrl=URL, **changes)+extra
            self.assertIsNone(parse(html))
            parser=WatchPage(URL)
            parser.feed(html)
            parser.close()
            return parser.observation(public_metadata=True)
        for proof in (player, native, player.replace('og:video','og:video:secure_url')):
            result=read(meta+proof)
            self.assertEqual((result.title,result.metadata_endpoint,result.duration),('Ocean currents',URL,180))
            self.assertIsNone(result.rating)
            self.assertNotIn('sig=private',repr(result))
        for invalid in (player,meta,meta+player.replace('https://player.example.org/embed/1?sig=private',URL),
                        meta+player.replace('https://player.example.org/embed/1?sig=private',URL+'?utm_source=test'),
                        meta+player.replace('https://player.example.org/embed/1?sig=private',URL+'/logo.png'),
                        meta+player.replace('https://player.example.org/embed/1?sig=private','https://127.0.0.1/'),
                        meta+player+player.replace('/embed/1','/embed/2'),meta+native+native,
                        meta+native+player.replace('https://','http://'),
                        meta+player+'<meta name="robots" content="noindex">',
                        meta.replace('Ocean currents','Other title')+player, meta+'<template>'+native+'</template>'):
            with self.subTest(invalid=invalid):
                self.assertIsNone(read(invalid))
        for restrictions in ({'isAccessibleForFree':False},{'hasPart':[]},{'regionsAllowed':['US']},
                             {'requiresSubscription':True},{'url':URL+'2'}):
            self.assertIsNone(read(meta+player,**restrictions))

    def test_same_page_actions_are_never_fetched_or_granted_reuse(self):
        watch = {'@type':'https://schema.org/WatchAction', 'target':URL}
        seek = {'@type':'SeekToAction', 'target':URL+'?t={seek_to_second_number}',
                'startOffset-input':'required name=seek_to_second_number'}
        for action in (watch, [seek]):
            html = page(potentialAction=action, license='https://creativecommons.org/licenses/by/4.0/')
            self.assertIsNone(parse(html))
            calls = []
            def fetch(url, *args, **kwargs):
                calls.append(url)
                return b'User-agent: *' if url.endswith('robots.txt') else html.encode()
            result, _ = observe(URL, ORIGIN, fetcher=fetch, sleep=lambda _:None, public_metadata=True)
            self.assertEqual(calls, [ORIGIN+'/robots.txt', URL])
            self.assertEqual((result.title, result.metadata_endpoint), ('Ocean currents', URL))
            self.assertIsNone(result.open_license)
            self.assertIsNone(result.rating)
            self.assertNotIn('seek_to_second_number', repr(result))

    def test_action_is_never_evidence_or_permission(self):
        def read(action, extra='', **changes):
            parser = WatchPage(URL)
            parser.feed(page(potentialAction=action, **changes)+extra)
            parser.close()
            return parser.observation(public_metadata=True)
        watch = {'@type':'WatchAction', 'target':URL}
        seek = {'@type':'SeekToAction', 'target':URL+'?start={seek_to_second_number}',
                'startOffset-input':'required name=seek_to_second_number'}
        for action in (None, {}, [], [watch, seek], [[watch]], {'@type':'WatchAction'},
                       dict(watch, target=URL+'2'), dict(watch, target={'urlTemplate':URL}),
                       dict(watch, target='https://other.example.org/watch/1'),
                       dict(watch, actionAccessibilityRequirement={'requiresSubscription':True}),
                       dict(watch, **{'@type':['WatchAction','BuyAction']}),
                       dict(watch, **{'@type':'SubscribeAction'}), dict(seek, target=URL),
                       dict(seek, target=URL+'?t={seek_to_second_number}&token=secret'),
                       dict(seek, target=URL+'/watch?t={seek_to_second_number}'),
                       dict(seek, **{'startOffset-input':'optional'})):
            with self.subTest(action=action):
                self.assertIsNone(read(action))
        for change in ({'embedUrl':None}, {'embedUrl':URL}, {'thumbnailUrl':None},
                       {'isAccessibleForFree':False}, {'requiresSubscription':True},
                       {'hasPart':[]}, {'regionsAllowed':['US']}, {'offers':{}},
                       {'actionAccessibilityRequirement':{}}, {'conditionsOfAccess':'Members only'}):
            with self.subTest(change=change):
                self.assertIsNone(read(watch, **change))
        for extra in ('<meta name="robots" content="noindex">', page(),
                      '<link rel="canonical" href="/other">',
                      '<script type="application/ld+json">{"@type":"WebPage","offers":{}}</script>'):
            self.assertIsNone(read(seek, extra))

    def test_structured_failure_logs_only_fixed_categories_and_host(self):
        marker='never-include-in-log'
        for field,value,reason in (
                ('url', URL+marker, 'identity'),
                ('name', '', 'title'),
                ('embedUrl', URL, 'self_player'),
                ('embedUrl', URL+'?utm_campaign='+marker, 'self_player'),
                ('embedUrl', {}, 'missing_player'),
                ('thumbnailUrl', ORIGIN+'/cover.jpg?key='+marker, 'thumbnail'),
                ('isAccessibleForFree', False, 'access'),
                ('hasPart', marker, 'has_part'),
                ('potentialAction', marker, 'action')):
            parser=WatchPage(URL)
            parser.feed(page(description=marker, **{field:value}))
            parser.close()
            with self.subTest(field=field):
                with self.assertLogs(level='INFO') as logs:
                    self.assertIsNone(parser.observation(public_metadata=True))
                self.assertEqual([r.getMessage() for r in logs.records],
                                 ['Watch host=media.example.org structured_exclusion='+reason])

    def test_structured_video_variants_and_cdn_metadata(self):
        for kind in (['Thing', 'VideoObject'], 'https://schema.org/VideoObject', 'schema:VideoObject'):
            for thumbnail in (['https://cdn.example.org/photo.jpg'],
                              {'@type': 'ImageObject', 'contentUrl': 'https://cdn.example.org/photo.jpg'}):
                result = parse(page(**{'@type': kind, 'thumbnailUrl': thumbnail,
                                      'embedUrl': 'https://player.example.org/embed/1'}))
                self.assertEqual(result.thumbnail, 'https://cdn.example.org/photo.jpg')
                self.assertEqual(result.title, 'Ocean currents')
        self.assertIsNotNone(parse(page().replace(URL, '/watch/1', 1)))
        self.assertIsNotNone(parse(page().replace('video.other', 'video')))
        self.assertIsNone(parse(page(**{'@type': ['VideoObject', 'NewsArticle']})))
        self.assertIsNone(parse(page(thumbnailUrl=['https://127.0.0.1/photo.jpg'])))
        self.assertIsNone(parse(page(embedUrl='https://127.0.0.1/embed/1')))

    def test_structured_description_fallback_requires_the_same_primary_video(self):
        for field in ('og','twitter'):
            title=f'<meta property="{field}:title" content="Ocean currents">'
            desc=f'<meta name="{field}:description" content="Continental shelves">'
            def source(tags, **values):
                return '<head>'+tags+'</head>'+page(**values)
            self.assertEqual(parse(source(title+desc)).description,'Continental shelves')
            self.assertEqual(parse(source(title+desc,description='Video detail')).description,'Video detail')
            self.assertEqual(parse(source(title+desc,description='')).description,'')
            self.assertIsNone(parse(source(title+desc,description=['untrusted'])).description)
            for tags in (desc,title+desc+desc.replace('shelves','ridges'),
                         title.replace('Ocean','Wind')+desc, title+desc.replace('shelves','x'*1030),
                         title+desc+'<meta property="og:url" content="https://other.example.org/watch/1">'):
                self.assertIsNone(parse(source(tags)).description)
            self.assertIsNone(parse(page()+title+desc).description)
            self.assertIsNone(parse(source(title+desc)+'<meta name="robots" content="nosnippet">'))

    def test_same_origin_labels_survive_both_structured_and_graph_observations(self):
        html='<a href="/watch/part">Ocean waves<script>hidden</script></a>'
        for public in (False,True):
            parser=WatchPage(URL)
            parser.feed(page()+html)
            observation=parser.observation(public_metadata=public)
            self.assertEqual(dict(observation.link_titles)[ORIGIN+'/watch/part'].strip(),'Ocean waves')
        parser=WatchPage(URL)
        parser.feed(f'<link rel="canonical" href="{URL}"><meta property="og:type" content="video.other">'
                    f'<meta property="og:title" content="Ocean currents"><meta property="og:image" content="{ORIGIN}/cover.jpg">'
                    f'<meta property="og:video" content="{ORIGIN}/player/one">'+html)
        self.assertEqual(dict(parser.graph_observation().link_titles)[ORIGIN+'/watch/part'].strip(),'Ocean waves')

    def test_cross_origin_links_are_hints_and_honor_no_follow(self):
        html = page() + '<a href="https://new.example.org/watch/lecture">Ocean lesson</a>' \
                      + '<a rel="nofollow" href="https://new.example.org/watch/hidden">Hidden</a>'
        observation = parse(html)
        self.assertEqual(observation.links, (ORIGIN+'/watch/next',))
        self.assertIn(('https://new.example.org/watch/lecture', ' Ocean lesson'), observation.external_links)
        self.assertNotIn('https://new.example.org/watch/hidden', dict(observation.external_links))

    def test_metadata_evidence_routes_nonstandard_public_video_path(self):
        url = ORIGIN+'/programs/ocean-current'
        self.assertFalse(target(url))
        self.assertTrue(target(url, metadata_evidence=True))
        for candidate in (ORIGIN, ORIGIN+'/articles/ocean', url+'?session=x',
                          url+'#player', url+'.jpg', 'https://127.0.0.1/programs/ocean'):
            self.assertFalse(target(candidate, metadata_evidence=True))
        def fetcher(value, *_args, **_kwargs):
            if value.endswith('/robots.txt'):
                return b'User-agent: *'
            return page().replace(URL, url).encode()
        self.assertEqual(observe(url, ORIGIN, fetcher=fetcher, sleep=lambda _:None)[0].title,
                         'Ocean currents')

    def test_private_or_non_video_targets(self):
        for url in (URL+'?token=example', URL+'/../secret', URL+'#player', URL+'.mp4',
                    'https://127.0.0.1/watch/1', ORIGIN+'/articles/watch/2', ORIGIN):
            self.assertFalse(target(url))

    def test_landing_page_hint_policy_and_opt_out(self):
        from backend.mobster.video_watch import landing_target,DiscoveryLanding
        from backend.mobster.video_crawl_runner import open_web_target
        from backend.mobster.video_discovery_providers import _hints
        from backend.mobster.video_demand import discovery_candidates
        parent=ORIGIN+'/articles/ocean'
        child='https://new.example.org/programmes/one'
        self.assertFalse(target(parent,metadata_evidence=True))
        self.assertTrue(landing_target(parent))
        self.assertTrue(landing_target(ORIGIN))
        self.assertTrue(landing_target(ORIGIN+'/'))
        self.assertFalse(open_web_target('https://www.youtube.com/',discovery_landing=True))
        for invalid in (parent+'?token=x',parent+'#fragment',ORIGIN+'/articles/../secret',
                        ORIGIN+'/articles/movie.mp4','https://127.0.0.1/articles/ocean'):
            self.assertFalse(landing_target(invalid))
        hits=list(_hints([{'url':parent,'title':'Ocean currents'}],'url',public_web_pages=True))
        self.assertEqual(discovery_candidates('ocean currents',hits,expand=False),[])
        self.assertEqual(discovery_candidates('ocean currents',hits,expand=True),hits)
        source=page().replace(URL,parent)
        obj={'@type':'VideoObject','name':'Ocean currents','url':child,
             'embedUrl':'https://player.example.org/embed/123'}
        source += '<script type="application/ld+json">'+json.dumps(obj)+'</script>'
        def inspect(html):
            return observe(parent,ORIGIN,fetcher=lambda u,*args,**kwargs:
                b'User-agent: *' if u.endswith('/robots.txt') else html.encode(),
                sleep=lambda _:None,public_metadata=True)
        with self.assertRaises(DiscoveryLanding) as caught:
            inspect(source)
        self.assertIn(child,caught.exception.metadata_links)
        self.assertNotIn('https://player.example.org/embed/123',caught.exception.links)
        self.assertIsNone(inspect(source+'<meta name="robots" content="noindex">')[0])

    def test_archive_lookup_keeps_vowel_signs_without_admitting_query_syntax(self):
        from urllib.parse import parse_qs, urlsplit
        from backend.mobster.video_search import archive_page
        with patch('backend.mobster.video_search.read_json',
                   return_value={'response':{'docs':[],'numFound':0}}) as fetch:
            for phrase in ('मराठी बातम्या', 'हिंदी संगीत', 'پاکستان کِرکٹ', 'தமிழ் பாடல்'):
                with self.subTest(phrase=phrase):
                    archive_page(None, phrase, 0, 20, discovery_recall=True)
                    query = parse_qs(urlsplit(fetch.call_args.args[1]).query)['q'][0]
                    for word in phrase.split():
                        self.assertIn('title:"'+word+'"', query)
            archive_page(None, 'गिटार" OR *:* (private:true)', 0, 20)
            query = parse_qs(urlsplit(fetch.call_args.args[1]).query)['q'][0]
            self.assertEqual(query, 'mediatype:movies AND (title:"गिटार" AND title:"or" AND '
                             'title:"private" AND title:"true") AND NOT access-restricted-item:true')

    def test_archive_demand_recall_preserves_original_safe_query_contract(self):
        from urllib.parse import parse_qs, urlsplit
        from backend.mobster.video_search import archive_page
        phrase='independent animated short films'
        with patch('backend.mobster.video_search.read_json',
                   return_value={'response':{'docs':[],'numFound':0}}) as fetch:
            archive_page(None,phrase,0,20,discovery_recall=True)
            broad=parse_qs(urlsplit(fetch.call_args.args[1]).query)
            self.assertEqual(fetch.call_count,1)
            self.assertIn('mediatype:movies',broad['q'][0])
            self.assertIn('NOT access-restricted-item:true',broad['q'][0])
            self.assertIn('(title:"animated" AND title:"short" AND title:"films")',broad['q'][0])
            self.assertEqual(broad['q'][0].count(' OR '),3)
            self.assertNotIn('sort[]',broad)
            archive_page(None,phrase,0,20)
            strict=parse_qs(urlsplit(fetch.call_args.args[1]).query)
            self.assertNotIn(' OR ',strict['q'][0])
            self.assertIn('sort[]',strict)
            archive_page(None,'show name season 1 episode 6',0,20,discovery_recall=True)
            numbered=parse_qs(urlsplit(fetch.call_args.args[1]).query)
            self.assertNotIn(' OR ',numbered['q'][0])
            archive_page(None,'how do glaciers shape valleys',0,20,discovery_recall=True)
            question=parse_qs(urlsplit(fetch.call_args.args[1]).query)
            self.assertNotIn('title:"how"',question['q'][0])
            self.assertNotIn('title:"do"',question['q'][0])
            self.assertIn('title:"glaciers"',question['q'][0])
            self.assertIn('title:"valleys"',question['q'][0])
        candidate=row('Animated short films','https://archive.org/details/test',provider='candidate')
        self.assertTrue(rank(phrase,[candidate]))
        self.assertFalse(rank('independent animated short films',[row(
            'Football match','https://archive.org/details/other',provider='candidate')]))

    def test_public_embed_identity_hints_are_not_player_fetches(self):
        from backend.mobster.video_discovery_urls import canonical_public_embed_watch
        from backend.mobster.video_watch import DiscoveryLanding
        parent=ORIGIN+'/articles/ocean'
        youtube='https://www.youtube.com/watch?v=abcdefghijk'
        vimeo='https://vimeo.com/123456'
        for raw, expected in (
            ('https://www.youtube-nocookie.com/embed/abcdefghijk?rel=0&start=10',youtube),
            ('https://player.vimeo.com/video/123456?title=0&byline=0',vimeo)):
            self.assertEqual(canonical_public_embed_watch(raw),expected)
        for raw in (
            'https://player.vimeo.com/video/123456?h=private',
            'https://www.youtube.com/embed/abcdefghijk?token=private',
            'https://www.youtube.com/embed/abcdefghijk?list=playlist',
            'https://www.youtube.com/embed/abcdefghijk?rel=0&rel=1',
            'https://www.youtube.com.evil.example/embed/abcdefghijk',
            'https://unrelated.example.org/embed/123',
            'https://127.0.0.1/embed/abcdefghijk',
            'http://www.youtube.com/embed/abcdefghijk'):
            self.assertIsNone(canonical_public_embed_watch(raw))
        html='<iframe src="https://www.youtube-nocookie.com/embed/abcdefghijk?rel=0" title="Ocean currents"></iframe>'
        html+='<iframe rel="nofollow" src="https://www.youtube.com/embed/12345678901"></iframe>'
        html+='<iframe src="https://player.vimeo.com/video/222222?h=private"></iframe>'
        html+='<script type="application/ld+json">'+json.dumps({
            '@type':'VideoObject','name':'Ocean currents lecture',
            'embedUrl':'https://player.vimeo.com/video/123456?title=0'})+'</script>'
        calls=[]
        def inspect(source):
            def fetcher(u,*args,**kwargs):
                calls.append(u)
                return b'User-agent: *' if u.endswith('/robots.txt') else source.encode()
            return observe(parent,ORIGIN,fetcher=fetcher,sleep=lambda _:None,public_metadata=True)
        with self.assertRaises(DiscoveryLanding) as caught:
            inspect(html)
        self.assertEqual(set(caught.exception.links),{youtube,vimeo})
        self.assertEqual(caught.exception.metadata_links,{youtube,vimeo})
        self.assertEqual(calls,[ORIGIN+'/robots.txt',parent])
        self.assertIsNone(inspect(html+'<meta name="robots" content="noindex">')[0])
        private=html+'<script type="application/ld+json">'+json.dumps({
            '@type':'VideoObject','isAccessibleForFree':False})+'</script>'
        self.assertIsNone(inspect(private)[0])

    def test_head_player_is_only_a_public_child_hint_after_final_page_checks(self):
        from backend.mobster.video_watch import DiscoveryLanding
        parent=ORIGIN+'/articles/feature'
        watch='https://www.youtube.com/watch?v=abcdefghijk'
        player='https://www.youtube-nocookie.com/embed/abcdefghijk'
        def read(head,body=''):
            calls=[]
            def get(url,*args,**kwargs):
                calls.append(url)
                return (b'User-agent: *' if url.endswith('/robots.txt') else
                        ('<head>'+head+'</head><body>'+body+'</body>').encode())
            try:
                observe(parent,ORIGIN,fetcher=get,sleep=lambda _:None,public_metadata=True)
            except DiscoveryLanding as error:
                return error.links
            finally:
                self.assertEqual(calls,[ORIGIN+'/robots.txt',parent])
        tag=f'<meta name="twitter:player" content="{player}">'
        alt=f'<meta property="og:video:url" content="{player}?rel=0">'
        self.assertEqual(read(tag+alt),{watch:''})
        self.assertEqual(read(tag, '<a href="'+watch+'">Northern lights</a>')[watch].strip(),
                         'Northern lights')
        self.assertEqual(read('',tag),{})
        self.assertEqual(read(tag+alt.replace('abcdefghijk','zzzzzzzzzzz')),{})
        self.assertEqual(read(tag.replace('embed/abcdefghijk','embed/abcdefghijk?token=private')),{})
        self.assertEqual(read('<template>'+tag+'</template>'),{})
        self.assertIsNone(read(tag,'<meta name="robots" content="nofollow">'))
        self.assertIsNone(read(tag,'<script type="application/ld+json">'
            '{"@type":"WebPage","isAccessibleForFree":false}</script>'))

    def test_share_and_lazy_embeds_nominate_only_canonical_videos(self):
        from backend.mobster.video_discovery_urls import canonical_public_embed_watch
        base = 'https://www.youtube.com/embed/abcdefghijk'
        canonical = 'https://www.youtube.com/watch?v=abcdefghijk'
        player = base + '?si=Qw1234567890AB_-&rel=0'
        self.assertEqual(canonical_public_embed_watch(player), canonical)
        for bad in (player+'&list=videos',player+'&si=another',player+'&token=private',
                    base+'?si=../secret','https://player.vimeo.com/video/12345?si=Qw1234567890AB_-'):
            self.assertIsNone(canonical_public_embed_watch(bad))
        parser = WatchPage(URL)
        parser.feed(f'<iframe src="about:blank" data-litespeed-src="{player}" title="Tour"></iframe>'
                    f'<iframe rel="nofollow" data-litespeed-src="{base[:-1]}0"></iframe>'
                    f'<iframe src="https://example.org/other" data-src="{base[:-1]}1"></iframe>'
                    f'<template><iframe data-src="{base[:-1]}2"></iframe></template>')
        self.assertEqual(parser.declared_links, {canonical:'Tour'})

    def test_late_video_and_creator_pages_survive_matching_directory_titles(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        from backend.mobster.video_demand import discovery_candidates
        items = [{'url': f'https://p{i}.example.org/artist/profile', 'title':'Ocean Band biography'}
                 for i in range(29)]
        better = [
            {'url':'https://events.example.org/tour/ocean-band-podcast-concert',
             'title':'Ocean Band on tour'},
            {'url':'https://recordings.example.org/watch/ocean-band', 'title':'Ocean Band playing live'},
            {'url':'https://recordings.example.org/watch/second', 'title':'Ocean Band interview'}]
        shortlist = _web_shortlist(items+better, 'ocean band')
        candidates = discovery_candidates('ocean band',shortlist,expand=True)
        top = [r['url'] for r in candidates[:8]]
        self.assertTrue(all(r['url'] in top for r in better))
        self.assertEqual(len(set(top)),len(top))
        self.assertEqual(len(shortlist),12)

    def test_web_provider_single_video_hints(self):
        from backend.mobster.video_discovery_providers import _hints
        canonical = 'https://www.youtube.com/watch?v=abcdefghijk'
        for url in (canonical, 'https://youtu.be/abcdefghijk?si=tracking',
                    'https://m.youtube.com/shorts/abcdefghijk'):
            rows = list(_hints([{'title': 'Example video', 'link': url}], 'link'))
            self.assertEqual([r['url'] for r in rows], [canonical])
        for url in (canonical+'&list=abc', canonical+'&token=private',
                    canonical+'&v=12345678901', 'https://youtube.com/results?search_query=test',
                    'https://www.youtube.com.evil.org/watch?v=abcdefghijk'):
            self.assertFalse(list(_hints([{'title': 'Example video', 'link': url}], 'link')))
        self.assertTrue(target(canonical))

    def test_outbound_public_players_match_anchors_but_never_replace_primary_page(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        from backend.mobster.video_watch import WatchPage
        player='https://geo.dailymotion.com/player/xabcd.html?video=xabc123'
        video='https://www.dailymotion.com/video/xabc123'
        raw=[player,player+'&token=secret','https://player.vimeo.com/video/12?h=secret',
             'https://www.dailymotion.com/embed/video/xabc123',video]
        items=[{'url':u,'title':'Ocean currents'} for u in raw]
        self.assertEqual([h['url'] for h in _web_shortlist(items,'ocean currents')],[video])
        parser=WatchPage(URL)
        parser.feed(''.join(f'<a href="{u}">Ocean currents</a>' for u in raw[:-1]))
        self.assertEqual(list(parser.external_links),[video])
        self.assertIsNone(parser.observation(public_metadata=True))

    def test_public_provider_fallback_and_optional_searches_request_all_audiences(self):
        from urllib.parse import parse_qs,urlsplit
        from backend.mobster import video_discovery_providers as inputs
        from backend.tests.test_video_provider_admission import metadata
        env={'MOBSTER_FREE_URL_DISCOVERY':'brave,google','MOBSTER_GOOGLE_CX':'fixture',
             'MOBSTER_GOOGLE_SEARCH_KEY':'fixture','MOBSTER_BRAVE_SEARCH_KEY':'fixture'}
        for public,strict in ((True,False),(False,False),(True,True)):
            opened=public and not strict
            with patch.dict(os.environ,{**env,'MOBSTER_WEB_STRICT_ADMISSION':str(strict)},clear=True), \
                 patch.object(inputs,'_request',return_value={'items':[],'results':[]}) as request, \
                 patch('backend.mobster.video_search.read_json',return_value={
                     'data':[metadata(nsfw=True,licence=None),metadata(privacy={'id':2})],
                     'total':2}) as sepia:
                sources={p.name:p for p in providers(public_index=public)}
                self.assertEqual(len(sources['sepia'].fetch('ocean')),int(opened))
                self.assertEqual(parse_qs(urlsplit(sepia.call_args.args[1]).query)['nsfw'],
                                 ['both' if opened else 'false'])
                for name,key,default in [('brave','safesearch','strict'),('google','safe','active')]:
                    sources[name].fetch('ocean')
                    self.assertEqual(parse_qs(urlsplit(request.call_args.args[0]).query)[key],
                                     ['off' if opened else default])

    def test_google_structured_video_hint_routes_opaque_public_page_only(self):
        from backend.mobster.video_discovery_providers import google, _hints
        url = ORIGIN + '/programs/ocean-current'
        item = {'title':'Ocean currents','link':url,
                'pagemap':{'videoobject':[{'name':'Ocean currents','duration':'PT3M'}]}}
        self.assertEqual(list(_hints([item], 'link')), [])
        with patch.dict(os.environ, {'MOBSTER_GOOGLE_CX':'fixture','MOBSTER_GOOGLE_SEARCH_KEY':'fixture'}), \
             patch('backend.mobster.video_discovery_providers._request', return_value={'items':[item]}):
            rows = list(google('ocean currents'))
        self.assertEqual(len(rows), 1)
        self.assertTrue(rows[0]['_metadata_evidence'])
        self.assertEqual(rows[0]['url'], url)
        doc = list(_hints([dict(item,link=ORIGIN+'/articles/ocean')],'link',structured_video=True))
        self.assertEqual(len(doc),1)
        self.assertTrue(doc[0]['_landing_page_hint'])
        for invalid in (url+'?session=x', 'https://127.0.0.1/programs/ocean'):
            self.assertEqual(list(_hints([dict(item,link=invalid)], 'link', structured_video=True)), [])

    def test_public_listing_does_not_require_reuse_license(self):
        from backend.mobster.video_provider_admission import inspect_public_watch
        hit = {'url':URL, 'title':'Hint'}
        observed = lambda *_: (parse(page()),2)
        self.assertEqual(inspect_public_watch(hit, observer=observed), (None,None))
        record, rating = inspect_public_watch(hit, observer=observed, public_metadata=True)
        self.assertEqual(record[4], 'Ocean currents')
        self.assertEqual(rating, 'TV-G')
        self.assertEqual(inspect_public_watch(hit, observer=lambda *_:(None,2), public_metadata=True), (None,None))

    def test_automatic_watch_metadata_requires_explicit_video_license(self):
        from backend.mobster.video_provider_admission import verify_public_watch
        hit = {'url': URL, 'title': 'Untrusted provider title'}
        def verify(**changes):
            return verify_public_watch(hit, observer=lambda *_: (parse(page(**changes)), 2))
        self.assertIsNone(verify())
        self.assertIsNone(verify(license='https://creativecommons.org/licenses/by-nc/4.0/'))
        self.assertIsNone(verify(license='https://creativecommonsXorg/licenses/by/4X0/'))
        self.assertIsNone(verify(license='https://creativecommons.org.evil.example/licenses/by/4.0/'))
        self.assertIsNone(verify(license='https://creativecommons.org/licenses/by/4.0/',
                                 isAccessibleForFree=False))
        result = verify(license='https://creativecommons.org/licenses/by/4.0/')
        self.assertEqual(result[1], URL)
        self.assertEqual(result[4], 'Ocean currents')

    def test_watch_uncertainty_is_not_withdrawal(self):
        from backend.mobster.video_sitemap_crawler import PublisherHTTPError
        def check(html):
            def reader(url, *args, **kwargs):
                if url.endswith('/robots.txt'):
                    return b'User-agent: *'
                if isinstance(html, Exception):
                    raise html
                return html
            return observe(URL, ORIGIN, fetcher=reader, sleep=lambda _: None)
        for html in (b'<html>Temporary page</html>',
                     page().replace('video.other', 'website').encode(),
                     page(thumbnailUrl='https://cdn.example.org/logo.jpg').encode()):
            with self.assertRaisesRegex(ValueError, 'inconclusive'):
                check(html)
        for html in (page().encode()+b'<meta name="robots" content="noindex">',
                     page(isAccessibleForFree=False).encode(),
                     b'', PublisherHTTPError(410)):
            self.assertIsNone(check(html)[0])
        self.assertEqual(check(page().encode())[0].title, 'Ocean currents')

    def test_robots_denial_before_fetch(self):
        requests = []
        def deny(url, *args, **kwargs):
            requests.append(url)
            return b'User-agent: *\nDisallow: /watch/'
        self.assertIsNone(observe(URL, ORIGIN, fetcher=deny)[0])
        self.assertEqual(requests, [ORIGIN+'/robots.txt'])

    def test_same_origin_video_api_validates_type_and_robots(self):
        from backend.mobster.video_provider_admission import video_endpoint,verify_video_response
        endpoint = ORIGIN+'/oembed'
        registry = [{'endpoints':[{'schemes':[ORIGIN+'/watch/*'],'url':endpoint}]}]
        self.assertEqual(video_endpoint(URL,registry),endpoint)
        registry[0]['endpoints'][0]['url']='https://other.example.org/oembed'
        self.assertIsNone(video_endpoint(URL,registry))
        data = dict(type='video',version='1.0',title='Ocean currents',width=800,height=600,
                    thumbnail_url=ORIGIN+'/photo.jpg',html='<iframe></iframe>')
        def verify(robots=b'User-agent: *'):
            def fetcher(url,*args,**kwargs):
                if url.endswith('/robots.txt'):
                    return robots
                self.assertTrue(url.startswith(endpoint+'?'))
                return json.dumps(data).encode()
            return verify_video_response(URL,endpoint,fetcher=fetcher,sleeper=lambda _:None)
        self.assertEqual(verify()[4],'Ocean currents')
        self.assertIsNone(verify(b'User-agent: *\nDisallow: /oembed'))
        data['type']='rich'
        self.assertIsNone(verify())

    def test_publisher_declared_oembed_uses_only_canonical_same_origin_video(self):
        from backend.mobster.video_provider_admission import declared_video_endpoint
        from backend.mobster.video_watch import InconclusiveWatch
        endpoint = ORIGIN+'/api/oembed.json'
        valid = endpoint+'?'+urlencode({'url':URL,'format':'json'})
        self.assertEqual(declared_video_endpoint(URL,valid),endpoint)
        for href in (valid.replace(ORIGIN,'https://other.example.org'),valid+'#bad',
                     valid.replace('format=json','format=xml'),valid+'&token=private',
                     valid.replace('format=json','url='+URL),valid.replace('oembed','lookup'),
                     endpoint+'?url='+URL+'2', endpoint+'?url='+URL+'&session=private',
                     endpoint+'?url='+URL+'%3Ftoken%3Dprivate', endpoint+'?url=%FF'):
            self.assertIsNone(declared_video_endpoint(URL,href))
        link = f'<link rel="alternate" type="application/json+oembed" href="{valid}">'
        canonical = f'<link rel="canonical" href="{URL}">'
        html = '<head>'+canonical+link+'</head>'
        calls = []
        def read(source,kind='video',robots=b'User-agent: *'):
            calls.clear()
            def fetcher(u,*a,**kw):
                calls.append(u)
                if u.endswith('/robots.txt'):
                    return robots
                if u == URL:
                    return source.encode()
                self.assertTrue(kw['metadata'])
                self.assertEqual(u,endpoint+'?url='+URL+'&format=json')
                return json.dumps(dict(type=kind,version='1.0',title='Ocean currents',
                    width=800,height=600,thumbnail_url=ORIGIN+'/image.jpg',
                    html='<iframe></iframe>')).encode()
            with patch('backend.mobster.video_provider_admission.publisher_video_registry',return_value=[]):
                return observe(URL,ORIGIN,fetcher=fetcher,sleep=lambda _:None,public_metadata=True)[0]
        obs = read(html)
        self.assertEqual((obs.title,obs.metadata_endpoint,obs.rating),('Ocean currents',endpoint,None))
        self.assertEqual(len(calls),3)
        self.assertIsNone(read(html+'<meta name="robots" content="noindex">'))
        self.assertEqual(len(calls),2)
        for source in (html.replace(canonical,''),html.replace('alternate','alternate nofollow'),
                       html.replace('</head>',link.replace('api/','api/v2/')+'</head>'),
                       html.replace(link,'')+'<body>'+link+'</body>',
                       html.replace(link,'')+'<body><head>'+link+'</head></body>',
                       html+'<meta property="og:type" content="article">'):
            with self.assertRaises(InconclusiveWatch):
                read(source)
            self.assertEqual(len(calls),2)
        with self.assertRaises(InconclusiveWatch):
            read(html,robots=b'User-agent: *\nDisallow: /api/')
        self.assertEqual(len(calls),2)
        with self.assertRaises(InconclusiveWatch):
            read(html,kind='rich')

    def test_explicit_schema_main_entity_without_og_or_duration(self):
        origin='https://unlisted-schema.example.org'
        url=origin+'/programme/ocean'
        video={'@type':'VideoObject','@id':url+'#video','name':'Ocean lecture',
               'thumbnailUrl':origin+'/cover.jpg','embedUrl':origin+'/player/one',
               'mainEntityOfPage':{'@id':url+'#webpage'}}
        def html(data,head=''):
            return head+'<script type="application/ld+json">'+json.dumps(data)+'</script>'
        def inspect(source,public=True):
            def get(u,*a,**kw):
                return b'User-agent: *' if u.endswith('/robots.txt') else source.encode()
            with patch('backend.mobster.video_provider_admission.publisher_video_registry',return_value=[]):
                return observe(url,origin,fetcher=get,sleep=lambda _:None,
                               public_metadata=public)[0]
        # Explicit mainEntityOfPage and exact publisher identity establish
        # primary video independently of a missing or generic OG type.
        result=inspect(html(video))
        self.assertEqual((result.title,result.duration,result.rating,result.metadata_endpoint),
                         ('Ocean lecture',None,None,url))
        generic='<meta property="og:type" content="website">'
        self.assertEqual(inspect(html(video,generic)).title,'Ocean lecture')
        with self.assertRaisesRegex(ValueError,'inconclusive'):
            inspect(html(video),public=False)
        detached={k:v for k,v in video.items() if k!='mainEntityOfPage'}
        graph={'@graph':[{'@type':'WebPage','@id':url+'#webpage','url':url,
                          'mainEntity':{'@id':video['@id']}},detached]}
        self.assertEqual(inspect(html(graph,generic)).title,'Ocean lecture')
        for invalid in (html(detached,generic),html(dict(video,mainEntityOfPage=origin+'/other')),
                        html(video,'<link rel="canonical" href="'+origin+'/other">'),
                        html(video,'<meta property="og:type" content="article">'),
                        html({'@graph':[video,dict(detached,name='Other video')]}),
                        html({'@graph':[video,{'@type':'Article','headline':'Article'}]})):
            with self.subTest(invalid=invalid),self.assertRaisesRegex(ValueError,'inconclusive'):
                inspect(invalid)
        for restricted in (html(dict(video,isAccessibleForFree=False)),
                           html({'@graph':[video,{'@type':'WebPage','url':url,'isAccessibleForFree':False}]}),
                           html(video,'<meta name="robots" content="noindex">')):
            self.assertIsNone(inspect(restricted))

    def test_permanent_move_is_only_a_public_crawl_nomination(self):
        from backend.mobster.video_sitemap_crawler import PublisherHTTPError
        from backend.mobster.video_watch import PermanentWatchMove
        destination='https://new.example.org/programmes/one'
        def check(status,location,public=True,robots=b'User-agent: *'):
            calls=[]
            def get(u,*args,**kwargs):
                calls.append(u)
                if u.endswith('/robots.txt'):
                    return robots
                raise PublisherHTTPError(status,location)
            try:
                result,_=observe(URL,ORIGIN,fetcher=get,sleep=lambda _:None,public_metadata=public)
            except PermanentWatchMove as error:
                result=tuple(error.links)
            self.assertEqual(calls,[ORIGIN+'/robots.txt',URL])
            return result
        self.assertEqual(check(308,destination),(destination,))
        self.assertEqual(check(301,'/programmes/one'),(ORIGIN+'/programmes/one',))
        for status,location,public in ((302,destination,True),(308,destination,False),
                (308,'https://127.0.0.1/programmes/one',True),
                (308,destination+'?token=secret',True),(308,URL,True)):
            self.assertIsNone(check(status,location,public))
        self.assertIsNone(check(308,'/programmes/one',robots=b'User-agent: *\nDisallow: /programmes/'))

    def test_native_video_requires_one_primary_item_and_never_fetches_media(self):
        head = (f'<link rel="canonical" href="{URL}"><meta property="og:type" content="video.other">'
                '<meta property="og:title" content="Ocean currents">')
        player = '<video poster="/still.jpg"><source src="/clip" type="video/mp4"></video>'
        def read(html, public=True):
            calls = []
            def fetch(url,*args,**kwargs):
                calls.append(url)
                return b'User-agent: *' if url.endswith('/robots.txt') else html.encode()
            with patch('backend.mobster.video_provider_admission.publisher_video_registry',return_value=[]):
                result = observe(URL,ORIGIN,fetcher=fetch,sleep=lambda _:None,public_metadata=public)[0]
            self.assertEqual(calls,[ORIGIN+'/robots.txt',URL])
            return result
        for media in (player, '<video controls poster="/still.jpg" src="/clip.webm"></video>'):
            result = read(head+media)
            self.assertEqual((result.title,result.thumbnail,result.metadata_endpoint),
                             ('Ocean currents',ORIGIN+'/still.jpg',URL))
            self.assertIsNone(result.rating)
            self.assertIsNone(result.open_license)
            self.assertNotIn('/clip',repr(result))
        self.assertIsNone(read(head+player+'<meta name="robots" content="noindex">'))
        with self.assertRaisesRegex(ValueError,'inconclusive'):
            read(head+player,False)
        for bad in (player+player, player.replace('video/mp4','audio/mpeg'),
                    player.replace('video/mp4','image/jpeg'), player.replace('/clip','/clip.mp3'),
                    player.replace('/clip','http://example.org/clip'),
                    player.replace('/clip','https://127.0.0.1/media'),
                    player.replace('/still.jpg','/logo.jpg'),player.replace('/still.jpg','/still.jpg?key=private'),
                    player.replace('video ', 'audio ').replace('</video>','</audio>'),
                    '<video poster="/still.jpg"><picture><source src="/clip.mp4"></picture></video>',
                    '<video poster="/still.jpg"></video><source src="/clip.mp4">',
                    '<script>'+player+'</script>', '<!--'+player+'-->','<textarea>'+player+'</textarea>',
                    '<template><template>'+player+'</template></template>'):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError,'inconclusive'):
                read(head+bad)
        for invalid in (head.replace(URL,ORIGIN+'/watch/other'), head.replace('video.other','article'),
                        head+'<meta property="og:video" content="not a URL">',
                        head.replace('og:type','unused')):
            with self.assertRaisesRegex(ValueError,'inconclusive'):
                read(invalid+player)

    def test_templates_cannot_create_metadata_or_queue_children(self):
        parser = WatchPage(URL)
        parser.feed('<template>'+page()+'</template>')
        parser.close()
        self.assertIsNone(parser.observation(public_metadata=True))
        self.assertEqual((parser.links,parser.external_links,parser.videos),({},{},[]))

    def test_independent_publisher_graph_and_registered_api_metadata(self):
        from backend.mobster.video_provider_admission import video_endpoint
        url = 'https://other.example.org/films/ocean-currents'
        origin = 'https://other.example.org'
        endpoint = origin+'/api/oembed.json'
        registry = [None, {'endpoints': [None, {'schemes': 7}]},
                    {'endpoints':[{'schemes':[origin+'/films/*'],'url':endpoint}]}]
        data = dict(type='video',version='1.0',title='Ocean currents',
                    width=800,height=600,thumbnail_url=origin+'/photo.jpg',
                    html='<iframe></iframe>')
        graph = (f'<link rel="canonical" href="{url}">'
                 '<meta property="og:type" content="video.other">'
                 '<meta property="og:title" content="Ocean currents">'
                 f'<meta property="og:image" content="{origin}/photo.jpg">'
                 f'<meta property="og:video" content="{origin}/player/1">')
        self.assertEqual(video_endpoint(url,registry), endpoint)
        self.assertIsNone(video_endpoint(origin+'/unmatched/1',registry))
        self.assertIsNone(video_endpoint(url+'?token=foo',registry))
        def check(html, robots=b'User-agent: *', public=True):
            calls = []
            def fetcher(u,*args,**kwargs):
                calls.append(u)
                if u.endswith('/robots.txt'):
                    return robots
                if u == url:
                    return html.encode()
                self.assertTrue(u.startswith(endpoint+'?'))
                return json.dumps(data).encode()
            with patch('backend.mobster.video_provider_admission.publisher_video_registry',
                       return_value=registry):
                result, _ = observe(url,origin,fetcher=fetcher,sleep=lambda _:None,
                                    public_metadata=public)
            return result,calls
        result,calls = check(graph)
        self.assertEqual((result.title,result.duration,result.rating,result.metadata_endpoint),
                         ('Ocean currents',None,None,url))
        self.assertEqual(calls,[origin+'/robots.txt',url])
        result,calls = check(f'<link rel="canonical" href="{url}">')
        self.assertEqual((result.title,result.metadata_endpoint),('Ocean currents',endpoint))
        self.assertEqual(len(calls),3)
        with self.assertRaisesRegex(ValueError,'inconclusive'):
            check(graph,public=False)
        for html in (graph.replace('video.other','article'),
                     graph+'<meta property="og:video" content="https://other.example.org/player/2">',
                     graph.replace(url,origin+'/films/different')):
            # Conflicting canonical or media evidence cannot become a graph result.
            parser = WatchPage(url)
            parser.feed(html)
            self.assertIsNone(parser.graph_observation())
        self.assertEqual(check(graph+'<meta name="robots" content="noindex">')[0],None)
        self.assertEqual(check(graph,robots=b'User-agent: *\nDisallow: /films/')[1],
                         [origin+'/robots.txt'])
        with self.assertRaisesRegex(ValueError,'inconclusive'):
            check(f'<link rel="canonical" href="{url}">',
                  robots=b'User-agent: *\nDisallow: /api/')
        data['type']='rich'
        with self.assertRaisesRegex(ValueError,'inconclusive'):
            check(f'<link rel="canonical" href="{url}">')

    def test_identifier_and_history_exclusion(self):
        for private in ('alice@example.org', 'phone 1234', 'my medical record',
                        'https://example.com', 'PASSWORD ocean', 'میرا پاسورڈ', 'ocean_567'):
            self.assertIsNone(keyword(private))
        for query in ('ocean currents', 'विज्ञान प्रयोग', 'کرکٹ', '料理'):
            self.assertEqual(len(keyword(query).split()), 1)
        with patch.dict(os.environ, {'MOBSTER_BRAVE_SEARCH_KEY':'unused'}, clear=True):
            self.assertEqual([p.name for p in providers()], ['sepia', 'archive'])

    def test_full_public_lookup_preserves_entity_and_episode(self):
        self.assertEqual(lookup_phrase('  Shah Rukh Khan '), 'shah rukh khan')
        self.assertEqual(lookup_phrase('Suits season 1 episode 6'), 'suits season 1 episode 6')
        self.assertIsNone(lookup_phrase('my patient record'))
        self.assertIsNone(lookup_phrase('alice@example.org'))
        self.assertIsNone(lookup_phrase('Suits season 1 5551234'))

    def test_numbered_media_and_compound_titles_keep_the_full_phrase(self):
        for phrase in ('GTA 6', 'F1 highlights', 'iPhone 16 review', 'PS5 gameplay',
                       '4K nature', '1080p wildlife', 'Spider-Man trailer', 'K-pop dance',
                       'Creator’s interview', 'मूवी 2 ट्रेलर', 'कंप्यूटर 3D वीडियो',
                       'Mythpat GTA 6 live stream'):
            with self.subTest(phrase=phrase):
                self.assertEqual(lookup_phrase(phrase),phrase.casefold())

    def test_numeric_ids_and_contact_data_stay_local_even_with_media_words(self):
        for phrase in ('123456', 'actor 123456 trailer', 'john42 video', 'id 7', 'room 2',
                       'my 4K video', 'OTP4 review', 'pin1 tutorial', 'phone 16 review',
                       'video 12 34 56','user 77 live','user-123 film', 'account-42 trailer',
                       'player ００７ highlights', 'suits S1E2 4', 'a@b.io video',
                       'https://media.example.org/4k', 'name.example video', 'bank-account video',
                       'street 25 review','GTA 6 9999999', 'password-clip', '123-456-7890',
                       'मेरी 4K वीडियो', 'actor 1234p', 'john_smith5', '12345 1080p'):
            with self.subTest(phrase=phrase):
                self.assertIsNone(lookup_phrase(phrase))

    def test_season_only_discovery_preserves_privacy_boundary(self):
        self.assertEqual(public_words('Suits season 1'), ['suits'])
        self.assertEqual(public_words('Suits series 02'), ['suits'])
        self.assertEqual(public_words('Suits season 1 episode 6'), ['suits'])
        self.assertIsNone(public_words('my season 1'))
        self.assertIsNone(public_words('Suits season 1 5551234'))
        self.assertIsNone(public_words('alice@example.org season 1'))

    def test_demands_keep_private_markers_ending_in_a_vowel_sign_local(self):
        for text in ('मेरा वीडियो', 'वीडियो मेरी', 'गीत मेरा पसंदीदा', 'मेरी',
                     'मेरा\u00a0कैमरा', 'सीखें मेरी Season 2'):
            with self.subTest(text=text):
                self.assertIsNone(public_words(text))
                self.assertIsNone(lookup_phrase(text))
                self.assertIsNone(keyword(text))
        for text in ('मराठी सिनेमा', 'कैमरा ठीक करें', 'सुमेरा संगीत'):
            self.assertEqual(lookup_phrase(text), text)

    def test_keyless_general_web_discovery_uses_original_publisher_hints(self):
        from backend.mobster.video_discovery_providers import firecrawl
        response = {'success':True,'data':{'web':[
            {'url':'https://unseen.example.org/watch/lesson','title':'Ocean currents'},
            {'url':'https://second.example.org/videos/lecture','title':'Ocean lesson'},
            {'url':'https://third.example.org/programs/lecture','title':'Ocean lecture'},
            {'url':'https://unseen.example.org/articles/ocean','title':'Article'},
            {'url':'https://127.0.0.1/watch/private','title':'Private'}]}}
        with patch.dict(os.environ, {'MOBSTER_FREE_URL_DISCOVERY':'firecrawl'}, clear=True), \
             patch('backend.mobster.video_discovery_providers._request',return_value=response) as request:
            provider = next(p for p in providers() if p.name=='firecrawl')
            self.assertTrue(provider.web_hints)
            rows = list(provider.lookup('ocean currents'))
            self.assertEqual([r['url'] for r in rows],
                             ['https://unseen.example.org/watch/lesson','https://second.example.org/videos/lecture',
                              'https://third.example.org/programs/lecture',
                              'https://unseen.example.org/articles/ocean'])
            self.assertTrue(rows[3]['_landing_page_hint'])
            self.assertEqual(rows[3]['content_type'],'discovery_only')
            self.assertTrue(rows[2]['_web_page_hint'])
            self.assertNotIn('_metadata_evidence', rows[2])
            endpoint, headers, body = request.call_args.args
            self.assertEqual(endpoint,'https://api.firecrawl.dev/v2/search')
            self.assertEqual(headers,{'Content-Type':'application/json'})
            query=json.loads(body)
            self.assertEqual(query['query'],'ocean currents video')
            self.assertNotIn('scrapeOptions',query)
            self.assertNotIn('includeDomains',query)
            self.assertNotIn('excludeDomains',query)
        with patch.dict(os.environ,{},clear=True):
            self.assertNotIn('firecrawl',[p.name for p in providers()])

    def test_general_web_never_excludes_a_publisher_on_repeat_queries(self):
        def response(hosts):
            return {'success':True,'data':{'web':[
                {'url':'https://'+host+'/watch/item-'+str(i),'title':'Video lesson '+str(i)}
                for i,host in enumerate(hosts)]}}
        dominant = response(['www.unseen.example.org']*5)
        mixed = response(['newpublisher.example.net']*4)
        with patch.dict(os.environ, {'MOBSTER_FREE_URL_DISCOVERY':'firecrawl'}, clear=True), \
             patch('backend.mobster.video_discovery_providers._request',
                   side_effect=[dominant,mixed,dominant,dominant,mixed]) as request:
            provider = next(p for p in providers() if p.name=='firecrawl')
            self.assertEqual(provider.interval,60)
            queries=('ocean currents','ocean currents','art history','unseen tutorials','unseen tutorials')
            for q,size in zip(queries,(5,4,5,5,4)):
                self.assertEqual(len(list(provider.lookup(q))),size)
            self.assertEqual(request.call_count,5)
            bodies=[json.loads(c.args[2]) for c in request.call_args_list]
            self.assertTrue(all('excludeDomains' not in b and b['safe'] is False for b in bodies))
            self.assertEqual([b['query'] for b in bodies],[q+' video' for q in queries])
            self.assertTrue(all(c.args[1]=={'Content-Type':'application/json'} for c in request.call_args_list))
            self.assertTrue(all('includeDomains' not in b and 'scrapeOptions' not in b for b in bodies))

    def test_one_lookup_per_request_even_after_duplicate_and_dominant_responses(self):
        from backend.mobster.video_discovery_providers import firecrawl
        shared_url='https://publisher.example.org/watch/video'
        duplicate={'success':True,'data':{'web':[{'url':shared_url,'title':'Lesson'}]*5}}
        mixed={'success':True,'data':{'web':[
            {'url':'https://publisher'+str(i)+'.example.org/watch/video','title':'Lesson'}
            for i in range(5)]}}
        dominant={'success':True,'data':{'web':[
            {'url':'https://publisher.example.org/watch/video-'+str(i),'title':'Lesson'}
            for i in range(5)]}}
        lookup=firecrawl
        with patch('backend.mobster.video_discovery_providers._request',
                   side_effect=[duplicate,mixed,dominant,TimeoutError(),mixed]) as request:
            for q in ('ocean','guitar','forest'):
                lookup(q)
            with self.assertRaises(TimeoutError):
                lookup('forest')
            self.assertEqual(request.call_count,4)
            lookup('art history')
            bodies=[json.loads(c.args[2]) for c in request.call_args_list]
            self.assertTrue(all('excludeDomains' not in b for b in bodies[:3]))
            self.assertNotIn('excludeDomains',bodies[3])
            self.assertNotIn('excludeDomains',bodies[4])

    def test_keyless_independent_index_grant_and_untrusted_hint_boundary(self):
        from urllib.parse import urlsplit, parse_qs
        from backend.mobster.video_discovery_providers import freeserp
        response={'ok':True,'index':'web','results':[
            {'url':'https://publisher.example.org/watch/film','title':'Ocean film',
             'snippet':'untrusted text','thumbnail_url':'https://publisher.example.org/preview.jpg'},
            {'url':'https://another.example.org/programs/film','title':'Ocean film'},
            {'url':'https://third.example.org/articles/film','title':'Ocean documentary article'},
            {'url':'https://127.0.0.1/watch/private','title':'Private'},
            {'url':'https://publisher.example.org/watch/film?token=private','title':'Tokenized'},
        ]}
        with patch.dict(os.environ, {}, clear=True):
            self.assertNotIn('freeserp',[p.name for p in providers()])
        with patch.dict(os.environ, {'MOBSTER_FREE_URL_DISCOVERY':'freeserp'}, clear=True), \
             patch('backend.mobster.video_discovery_providers._request',return_value=response) as request:
            provider=next(p for p in providers() if p.name=='freeserp')
            self.assertEqual(provider.interval,5)
            self.assertTrue(provider.web_hints)
            hits=list(provider.lookup('ocean currents'))
            self.assertEqual([h['url'] for h in hits],
                ['https://publisher.example.org/watch/film',
                 'https://another.example.org/programs/film',
                 'https://third.example.org/articles/film'])
            self.assertTrue(hits[1]['_web_page_hint'])
            self.assertTrue(hits[2]['_landing_page_hint'])
            self.assertEqual(hits[2]['content_type'],'discovery_only')
            self.assertIsNone(hits[0]['thumbnail_url'])
            self.assertNotIn('description',hits[0])
            self.assertEqual(request.call_count,1)
            url,headers=request.call_args.args
            self.assertEqual(urlsplit(url).hostname,'freeserp.ai')
            self.assertEqual(urlsplit(url).path,'/api.php')
            self.assertEqual(parse_qs(urlsplit(url).query),
                             {'index':['web'],'q':['ocean currents video'],'size':['100']})
            self.assertEqual(headers['X-Agent'],'MobsterVideoBot/1.0')
            self.assertNotIn('Authorization',headers)
        for invalid in ({'ok':False,'index':'web','results':[]},
                        {'ok':True,'index':'sites','results':[]},
                        {'ok':True,'index':'web','engine_fallback':True,'results':[]},
                        {'ok':True,'index':'web'},
                        {'ok':True,'index':'web','results':[{}]*101}):
            with patch('backend.mobster.video_discovery_providers._request',return_value=invalid):
                with self.assertRaises(ValueError):
                    list(freeserp('ocean'))

    def test_video_path_diagnostic_uses_one_lookup_without_changing_defaults(self):
        with patch.dict(os.environ,{'MOBSTER_FREE_URL_DISCOVERY':'firecrawl'},clear=True), \
             patch('backend.mobster.video_discovery_providers._request',
                   return_value={'success':True,'data':{'web':[]}}) as get:
            for options in ({'video_paths':True},{}):
                source=next(p for p in providers(**options) if p.name=='firecrawl')
                self.assertEqual(source.interval,60)
                self.assertEqual(source.lookup('ocean currents'),[])
            requests=[json.loads(call.args[2]) for call in get.call_args_list]
            self.assertEqual([body.pop('query') for body in requests],
                             ['ocean currents inurl:video','ocean currents video'])
            self.assertEqual(requests[0],requests[1])

    def test_full_web_page_discovers_deep_watch_links_without_growing_the_queue(self):
        from backend.mobster.video_discovery_providers import freeserp
        items=[{'url':f'https://press{i}.example.org/articles/ocean','title':'Ocean stories'}
               for i in range(99)]
        items.append({'url':ORIGIN+'/watch/current','title':'Ocean currents'})
        with patch('backend.mobster.video_discovery_providers._request',
                   return_value={'index':'web','ok':True,'results':items}) as get:
            hits=freeserp('ocean currents')
        get.assert_called_once()
        self.assertEqual(len(hits),12)
        self.assertEqual(hits[0]['url'],items[-1]['url'])

    def test_deep_web_shortlist_reserves_direct_publishers_without_more_calls(self):
        from backend.mobster.video_discovery_providers import freeserp
        from backend.mobster.video_demand import discovery_candidates
        items = [{'url':f'https://news{i}.example.org/articles/one','title':'Ocean currents'}
                 for i in range(31)]
        direct = [{'url':f'https://p{i}.example.org/watch/one','title':'Ocean currents'}
                  for i in range(4)]
        items += [{'url':ORIGIN+'/watch/unrelated','title':'Moon landing','snippet':'ocean currents'},
                  {'url':ORIGIN+'/watch/token?key=private','title':'Ocean currents'},
                  direct[0], dict(direct[0],url='https://www.p0.example.org/watch/one/'),
                  dict(direct[0],url='https://p0.example.org/watch/two'), *direct[1:]]
        with patch('backend.mobster.video_discovery_providers._request',
                   return_value={'index':'web','ok':True,'results':items}) as get:
            hits = list(freeserp('ocean currents'))
        get.assert_called_once()
        self.assertEqual(len(hits), 12)
        self.assertEqual([h['url'] for h in hits[:3]], [r['url'] for r in direct[:3]])
        self.assertEqual([h['url'] for h in hits[3:]], [r['url'] for r in items[:9]])
        self.assertEqual(len(discovery_candidates('ocean currents',hits,expand=True)), 7)
        self.assertNotIn('snippet', json.dumps(hits))
        self.assertNotIn('private', json.dumps(hits))

    def test_single_anonymous_lookup_exposes_deeper_publishers_in_same_hint_budget(self):
        from backend.mobster.video_discovery_providers import firecrawl
        items=[{'url':f'https://busy.example.org/watch/{i}','title':'Ocean currents'} for i in range(17)]
        items.extend([dict(items[0]),{'url':'https://two.example.org/watch/lesson','title':'Ocean currents'},
                      {'url':'https://three.example.org/video/film','title':'Ocean currents'}])
        with patch('backend.mobster.video_discovery_providers._request',
                   return_value={'success':True,'data':{'web':items}}) as lookup:
            hits=list(firecrawl('ocean currents'))
        lookup.assert_called_once()
        self.assertEqual(len(hits),12)
        self.assertEqual([r['url'] for r in hits[:3]],[items[i]['url'] for i in (0,18,19)])
        self.assertEqual(json.loads(lookup.call_args.args[2])['limit'],20)
        self.assertEqual(len({h['url'] for h in hits}),12)

    def test_complete_video_leads_can_replace_unrelated_single_host_pages(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        weak = [{'url': f'https://directory{i}.example.org/places/city', 'title': 'City tourism'}
                for i in range(12)]
        complete = [{'url': f'https://tv{i}.example.org/watch/guide', 'title': 'City food guide'}
                    for i in range(9)]
        hits = _web_shortlist(weak + complete, 'city food guide')
        self.assertEqual(len(hits), 12)
        self.assertEqual([r['url'] for r in hits if '/watch/' in r['url']],
                         [r['url'] for r in complete[:6]])
        self.assertEqual([r['url'] for r in hits.alternatives], [r['url'] for r in complete[6:]])
        # Never remove another publisher's only complete lead for a tie.
        for r in weak:
            r['title'] = 'City food guide'
        tied = _web_shortlist(weak + complete, 'city food guide')
        self.assertEqual([r['url'] for r in tied[3:]], [r['url'] for r in weak[:9]])

    def test_dominant_first_page_keeps_distinct_deeper_routes_with_topic_evidence(self):
        from backend.mobster.video_discovery_providers import firecrawl
        from backend.mobster.video_demand import discovery_candidates
        query='ocean currents'
        first=[{'url':f'https://busy.example.org/watch/{i}','title':'Ocean currents'}
               for i in range(12)]
        other=[{'url':'https://a.example.org/programmes/one','title':'Ocean currents'},
               {'url':'https://b.example.org/articles/coast','title':'Ocean currents'},
               {'url':'https://c.example.org/programmes/shores','title':'Ocean shores',
                'description':'a public guide to currents'}]
        items=first+[
            {'url':'https://x.example.org/lesson/1','title':'Unrelated','snippet':query},
            {'url':'https://y.example.org/articles/z','title':'Ocean only'},
            other[0],dict(other[0],url='https://www.a.example.org/programmes/two'),
            *other[1:]]
        with patch('backend.mobster.video_discovery_providers._request',
                   return_value={'success':True,'data':{'web':items}}) as lookup:
            hits=firecrawl(query)
        lookup.assert_called_once()
        self.assertEqual(len(hits),12)
        self.assertEqual([h['url'] for h in hits[:9]],[i['url'] for i in first[:9]])
        self.assertEqual({h['url'] for h in hits[9:]},{i['url'] for i in other})
        self.assertNotIn('public guide',json.dumps(hits))
        matches=discovery_candidates(query,hits,expand=True)
        self.assertTrue({i['url'] for i in other}.issubset({h['url'] for h in matches}))
        self.assertNotIn('_hint_coverage',json.dumps(matches))
        self.assertTrue(next(h for h in matches if h['url']==other[1]['url'])['_landing_page_hint'])

    def test_later_web_page_does_not_replace_the_only_hint_for_an_origin(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        items=[{'url':f'https://p{i}.example.org/program/one','title':'Ocean currents'}
               for i in range(15)]
        self.assertEqual([h['url'] for h in _web_shortlist(items,'ocean currents')],
                         [item['url'] for item in items[:12]])

    def test_partial_titles_share_first_turn_without_suppressing_same_site_videos(self):
        from backend.mobster.video_demand import discovery_candidates
        query = 'porto street food'
        partial = [row('Street food in Lima', ORIGIN+'/watch/lima'+str(i),provider='web')
                   for i in range(12)]
        alternate = row('Street food', 'https://www.media.example.org/watch/travel', provider='web')
        alternate['_hint_coverage'] = 3
        other = row('Porto food', 'https://other.example.org/watch/guide', provider='web')
        complete = [row('Porto street food', ORIGIN+'/watch/porto'+str(i),provider='web')
                    for i in range(3)]
        hints = [*partial, alternate, other, *complete]
        shortlisted = discovery_candidates(query, hints, expand=True)
        self.assertEqual([x['url'] for x in shortlisted],
                         [x['url'] for x in [*complete, other, alternate, *partial]])
        self.assertNotIn('_hint_coverage', repr(shortlisted))
        self.assertEqual(alternate['_hint_coverage'], 3)
        self.assertEqual(len(discovery_candidates(query, partial, expand=True)), len(partial))
        self.assertEqual(len(discovery_candidates(query, partial, expand=False)), len(partial))

    def test_weak_direct_hint_wins_only_a_topic_tie(self):
        from backend.mobster.video_discovery_providers import _hints
        from backend.mobster.video_demand import discovery_candidates
        query = 'forest streams and river habitats'
        items = [{'url':ORIGIN+'/program/all','title':'Forest streams'},
                 {'url':ORIGIN+'/watch/one','title':'Forest streams'},
                 {'url':ORIGIN+'/watch/two','title':'Other animals'}]
        def picked():
            hits = _hints(items,'url',public_web_pages=True,submitted=query)
            return discovery_candidates(query,hits,expand=True)[0]['url']
        self.assertEqual(picked(), items[1]['url'])
        items[0]['title'] = 'Forest streams and river habitats'
        self.assertEqual(picked(), items[0]['url'])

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


@unittest.skipUnless(psycopg is not None and (native_available() or pgserver is not None),
                     'requires psycopg and native PostgreSQL or pgserver')
class DurableTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.temp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(cls.temp.cleanup)
        cls.pg = (NativePostgres(cls.temp.name) if native_available()
                  else pgserver.get_server(cls.temp.name))
        cls.addClassCleanup(cls.pg.cleanup)
        with cls.connect() as db:
            apply_migrations(db)
            assert not apply_migrations(db)
            assert migration_status(db)['ready']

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
        self.addCleanup(self.service.watch_pool.shutdown)

    def search(self, query='ocean currents', *, live_wait=False, **params):
        api = SearchGateway(None, enabled=True, safe_only=True, public_index=self.service.public_index, index_connection_factory=self.connect,
                            cursor_secret=b'x'*32, discovery=self.service,live_wait=live_wait)
        status = []
        body = api(dict(PATH_INFO='/search', REQUEST_METHOD='GET', QUERY_STRING=urlencode(dict(q=query, **params))),
                   lambda code, headers: status.append(code))
        self.assertEqual(status, ['200 OK'])
        return json.loads(body[0])

    def test_fast_provider_completion_keeps_android_polling_for_pending_publisher(self):
        with patch.object(self.service,'start'):
            first=self.search(live_wait=True)
            self.assertEqual((first['discovery'],first['results']),('discovering',[]))
            self.assertTrue(run_one(self.connect,lambda *_:(parse(page()),2)))
            polled=self.search(live_wait=True)
            self.assertEqual(polled['discovery'],'partial')
            self.assertEqual([r['url'] for r in polled['results']],[URL])
            self.assertEqual(len(self.calls),1)

    def test_strong_first_page_dispatches_before_cache_and_reuses_global_work(self):
        from datetime import datetime, timezone
        from backend.mobster.video_index import search_index
        from backend.mobster.video_provider_admission import persist_public_watch
        now = datetime.now(timezone.utc)
        self.service.public_index = True
        with self.connect() as db:
            for i in range(4):
                host = f'cached{i}.example.org'
                url = f'https://{host}/watch/one'
                persist_public_watch(db, (identity(url), url, url, host,
                    'Ocean currents lesson', ORIGIN+'/picture.jpg', 80, now, None, None))
            batch, _ = search_index(db, 'ocean currents', 0, 10, public_index=True)
            self.assertFalse(insufficient('ocean currents', batch))
        sent = threading.Event()
        release = threading.Event()
        def lookup(phrase):
            self.calls.append(phrase)
            sent.set()
            release.wait(5)
            return [row('Ocean currents unverified', URL, provider='candidate')]
        self.service.sources = (Provider('web', lookup, 5, web_hints=True),)
        def read(*args, **kwargs):
            if not sent.wait(2):
                raise AssertionError('cache ran before dispatch')
            return search_index(*args, **kwargs)
        with patch.object(self.service, 'start'), patch('backend.mobster.video_index.search_index', side_effect=read):
            try:
                first = self.search(live_wait=True)
                self.assertEqual(len(first['results']), 4)
                self.assertEqual(first['discovery'], 'discovering')
                self.assertEqual(self.search()['results'], first['results'])
            finally:
                release.set()
                self.service.workers.shutdown(wait=True)
            self.assertEqual(len(self.search(kind='refresh')['results']), 4)
        self.assertEqual(self.calls, ['ocean currents'])
        self.assertTrue(run_one(self.connect, lambda *a, **kw:(parse(page()),2),public_metadata=True))
        refreshed = self.search(kind='refresh')
        self.assertEqual(refreshed['results'][0]['title'], 'Ocean currents')
        self.assertEqual(len(refreshed['results']), 5)
        self.assertNotIn('unverified',repr(refreshed))

    def test_global_recall_survives_lexical_miss_but_never_withdrawal(self):
        from backend.mobster.video_provider_admission import persist_public_watch
        self.service.public_index = True
        key = self.service._fingerprint('ocean currents')
        self.service.remember(key, [row('Engine label',URL,provider='candidate')])
        with patch('backend.mobster.video_index.search_index', return_value=([],False)):
            self.assertFalse(self.search(kind='refresh')['results'])
            with self.connect() as db:
                persist_public_watch(db, (identity(URL), URL, URL, 'media.example.org',
                    'Ocean currents', ORIGIN+'/picture.jpg', 80, None, None, None))
            self.assertEqual([r['title'] for r in self.search(kind='refresh')['results']], ['Ocean currents'])
            with self.connect() as db:
                db.execute('UPDATE mobster_video_crawl_source SET enabled=false WHERE origin=%s',(ORIGIN,))
            self.assertFalse(self.search(kind='refresh')['results'])
            with self.connect() as db:
                db.execute('UPDATE mobster_video_crawl_source SET enabled=true WHERE origin=%s',(ORIGIN,))
                db.execute("UPDATE mobster_video_search_document SET admission_kind='legacy'")
            self.assertFalse(self.search(kind='refresh')['results'])
        self.assertEqual(self.calls, [])

    def test_first_response_can_finish_before_the_last_provider_lookup(self):
        # Keep a second independent lookup in flight until the client returns.
        # The first lookup can already commit verified publisher evidence.
        slow_started = threading.Event()
        release = threading.Event()
        finished = threading.Event()
        def slow(word):
            slow_started.set()
            release.wait(5)
            finished.set()
            return []
        self.service.public_index = True
        self.service.sources = (self.service.sources[0], Provider('slow', slow, 10))
        def observe(url, origin, **kwargs):
            if not slow_started.wait(2):
                raise AssertionError('second lookup never started')
            return parse(page().split('<a ', 1)[0]), 2
        with patch.object(self.service, 'scan'), \
                patch('backend.mobster.video_demand.run_one',
                      side_effect=lambda conn, **kw: run_one(conn, observe, **kw)):
            try:
                start = time.monotonic()
                first = self.search(live_wait=True)
                elapsed = time.monotonic() - start
                self.assertEqual([item['url'] for item in first['results']], [URL])
                self.assertEqual(first['discovery'], 'discovering')
                self.assertFalse(finished.is_set())
                self.assertLess(elapsed, 2)
                self.assertEqual(self.calls, ['ocean currents'])
            finally:
                release.set()
                self.service.close()
        self.assertTrue(finished.is_set())

    def test_unrelated_watch_completion_does_not_end_the_live_wait(self):
        from backend.mobster.video_index import search_index
        self.service.public_index = True
        reread = threading.Event()
        def delayed(word):
            # Wake the waiting gateway once without committing a match.
            unrelated = Future()
            unrelated.set_result(True)
            self.service._watch_finished(unrelated)
            if not reread.wait(2):
                raise AssertionError('gateway did not reread after the first signal')
            return [row('Ocean currents', URL, provider='fixture')]
        self.service.sources = (Provider('delayed', delayed, 10),)
        def read(*args, **kwargs):
            results = search_index(*args, **kwargs)
            if reader.call_count == 2:
                self.assertFalse(results[0])
                reread.set()
            return results
        def observe(url, origin, **kwargs):
            return parse(page().split('<a ', 1)[0]), 2
        with patch.object(self.service, 'scan'), \
                patch('backend.mobster.video_index.search_index', side_effect=read) as reader, \
                patch('backend.mobster.video_demand.run_one',
                      side_effect=lambda conn, **kw: run_one(conn, observe, **kw)):
            try:
                first = self.search(live_wait=True)
                self.assertTrue(reread.is_set())
                self.assertEqual([item['url'] for item in first['results']], [URL])
                self.assertLessEqual(reader.call_count, 4)
            finally:
                reread.set()
                self.service.close()

    def test_first_response_includes_publisher_commit_after_lookup_finishes(self):
        # Synchronize the publisher at the precise gap between provider
        # completion and deadline. The worker and gateway use separate connections.
        self.service.public_index = True
        ready = threading.Event()
        def observe_after_lookup(url, origin, **kwargs):
            if not ready.wait(4):
                raise AssertionError("gateway never waited for the publisher")
            return parse(page().split('<a ', 1)[0]), 2
        def wait_for_commit(tasks, timeout, **kwargs):
            if len(tasks) == 1:
                ready.set()
            return wait(tasks, timeout=timeout, **kwargs)
        with patch.object(self.service, 'scan'), \
                patch('backend.mobster.search_gateway.wait', side_effect=wait_for_commit) as paused, \
                patch('backend.mobster.video_demand.run_one',
                      side_effect=lambda conn, **kw: run_one(conn, observe_after_lookup, **kw)):
            try:
                first = self.search(live_wait=True)
                self.assertEqual([item['url'] for item in first['results']], [URL])
                self.assertEqual(first['discovery'], 'partial')
                self.assertEqual(self.calls, ['ocean currents'])
                self.assertTrue(0 < paused.call_args.kwargs['timeout'] <= 3)
                with patch.object(self.service,'watch_checkpoint',side_effect=AssertionError):
                    self.assertEqual(self.search(live_wait=True)['results'], first['results'])
            finally:
                ready.set()
                self.service.close()

    def test_first_page_collects_one_newly_embedded_public_hit_without_redispatch(self):
        from backend.mobster.video_watch import Observation
        initial_read = threading.Event()
        embedded = threading.Event()
        title = "Tides and waves"
        self.service.public_index = True
        self.service.semantic = (object(),.85)
        def check(url, origin, **kwargs):
            if not initial_read.wait(2):
                raise AssertionError('semantic read never started')
            return Observation(title,ORIGIN+'/still.jpg',180,None,(),None,
                               metadata_endpoint=URL),2
        def refresh(connect, encoder):
            with connect() as db:
                visible = db.execute("SELECT count(*) FROM mobster_public_video_search_document").fetchone()[0]
            if visible:
                embedded.set()
            return dict(written=visible,next_after_key=None)
        def recall(db, encoder, threshold, query, position, count, **policy):
            if not embedded.is_set():
                initial_read.set()
                return [],False
            found = db.execute('SELECT watch_url FROM mobster_public_video_search_document WHERE title=%s',
                               (title,)).fetchall()
            return [row(title,url,provider='Index') for url, in found],False
        api = SearchGateway(None,enabled=True,rust_enabled=False,public_index=True,
            index_connection_factory=self.connect, cursor_secret=b'x'*32, discovery=self.service,
            live_wait=True,semantic=self.service.semantic)
        def request(kind):
            output=api(dict(PATH_INFO='/search',REQUEST_METHOD='GET',
                QUERY_STRING=urlencode(dict(q='ocean currents',kind=kind))),lambda status,headers:None)
            return json.loads(output[0])
        with patch.object(self.service,'scan'), \
             patch('backend.mobster.video_demand.run_one',side_effect=lambda connect,**kw:run_one(connect,check,**kw)), \
             patch('backend.mobster.video_semantic_search.refresh_public',side_effect=refresh), \
             patch('backend.mobster.video_semantic_search.recall',side_effect=recall) as reader:
            try:
                first=request('video')
                self.assertEqual([item['url'] for item in first['results']],[URL])
                self.assertEqual(first['results'][0]['relevance_tier'],25)
                self.assertEqual(reader.call_count,2)
                self.assertEqual([call.args[4:] for call in reader.call_args_list],[(0,5),(0,5)])
                self.assertEqual(request('refresh')['results'],first['results'])
                self.assertEqual(reader.call_count,3)
                self.assertEqual(len(self.calls),1)
            finally:
                self.service.close()

    def test_empty_live_wait_respects_budget_and_never_serves_hints(self):
        checkpoint = Future()
        dispatched = []
        dispatch = self.service.dispatch
        def capture(ticket):
            dispatched.append(dispatch(ticket))
            return dispatched[-1]
        with patch.object(self.service,'start'), \
                patch.object(self.service,'dispatch',side_effect=capture), \
                patch.object(self.service,'watch_checkpoint',return_value=checkpoint), \
                patch('backend.mobster.search_gateway.LIVE_WAIT_SECONDS',0.15):
            start = time.monotonic()
            first = self.search(live_wait=True)
            self.assertLess(time.monotonic() - start, 2)
            self.assertEqual((first['discovery'], first['results']), ('discovering', []))
            # The bounded response can precede the queue transaction's commit.
            self.assertEqual(len(dispatched), 1)
            self.assertEqual(dispatched[0].result(timeout=5), 'partial')
            self.assertEqual(len(self.calls), 1)
            with self.connect() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_validation').fetchone(), (1,))
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document').fetchone(), (0,))

    def test_refresh_is_read_only_before_during_and_after_publisher_cooldown(self):
        self.service.public_index=True
        with patch.object(self.service,'start') as start, patch.object(self.service,'dispatch') as dispatch, \
                patch('backend.mobster.video_discovery_topics.record_gap') as record:
            self.assertIsNone(self.search(kind='refresh')['recheck_after_seconds'])
            self.assertEqual(self.search('my password',kind='refresh')['discovery'],'limited')
            with self.connect() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_demand').fetchone(),(0,))
                key,_,_=self.service.consider(db,'ocean currents',[])[1]
                enqueue(db,[URL],2,key)
                db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()+interval '18 seconds'")
                deadline=db.execute("SELECT expires_at FROM mobster_video_demand").fetchone()
            response=self.search('Ocean  Currents',kind='refresh')
            self.assertEqual(response['results'],[])
            self.assertEqual(response['recheck_after_seconds'],25)
            self.assertNotIn(ORIGIN,json.dumps(response))
            self.assertIsNone(self.search('wind energy',kind='refresh')['recheck_after_seconds'])
            with self.connect() as db:
                self.assertEqual(db.execute('SELECT expires_at FROM mobster_video_demand').fetchone(),deadline)
                self.assertIsNone(claim(db,public_metadata=True))
                db.execute("UPDATE mobster_video_crawl_source SET enabled=false")
            self.assertIsNone(self.search(kind='refresh')['recheck_after_seconds'])
            with self.connect() as db:
                db.execute("UPDATE mobster_video_crawl_source SET enabled=true,watch_after=now()")
                db.execute("DELETE FROM mobster_video_demand")
                finish(db,claim(db,public_metadata=True),parse(page()),2)
            result=self.search(kind='refresh')
            self.assertEqual([r['url'] for r in result['results']],[URL])
            self.assertIsNone(result['recheck_after_seconds'])
            with self.connect() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_demand').fetchone(),(0,))
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_provider_budget').fetchone(),(0,))
            start.assert_not_called()
            dispatch.assert_not_called()
            record.assert_not_called()

    def test_ready_query_linked_job_keeps_empty_refresh_alive(self):
        self.service.public_index=True
        with self.connect() as db:
            key,_,_=self.service.consider(db,'ocean currents',[])[1]
            enqueue(db,[URL],2,key)
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()-interval '2 seconds'")
        with patch.object(self.service,'start') as start, patch.object(self.service,'dispatch') as dispatch:
            pending=self.search(kind='refresh')
            self.assertEqual(pending['results'],[])
            self.assertEqual(pending['discovery'],'discovering')
            self.assertEqual(pending['recheck_after_seconds'],10)
            self.assertIsNone(self.search('wind energy',kind='refresh')['recheck_after_seconds'])
            start.assert_not_called()
            dispatch.assert_not_called()
        with self.connect() as db:
            db.execute("UPDATE mobster_video_watch_job SET outcome='retry'")
        self.assertIsNone(self.search(kind='refresh')['recheck_after_seconds'])

    def test_sports_news_alone_does_not_cancel_the_pending_highlights_refresh(self):
        from backend.mobster.video_provider_admission import persist_public_watch
        self.service.public_index = True
        report = ORIGIN+'/watch/report'
        def publish(db, url, title):
            persist_public_watch(db, (identity(url),url,url,'media.example.org',title,
                                      ORIGIN+'/cover.jpg',120,None,None,None,None))
        with self.connect() as db:
            publish(db,report,'Local Cricket News Highlights')
            key,_,_ = self.service.consider(db,'cricket highlights',[])[1]
            enqueue(db,[URL],2,key)
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()+interval '18 seconds'")
        with patch.object(self.service,'dispatch') as dispatch:
            pending = self.search('cricket highlights',kind='refresh')
            self.assertEqual(pending['results'],[])
            self.assertEqual(pending['recheck_after_seconds'],25)
            news = self.search('cricket news highlights',kind='refresh')
            self.assertEqual([item['url'] for item in news['results']],[report])
            with self.connect() as db:
                publish(db,URL,'Hundreds Highlights of cricket')
            ready = self.search('cricket highlights',kind='refresh')
            self.assertEqual([item['url'] for item in ready['results']],[URL,report])
            self.assertIsNone(ready['recheck_after_seconds'])
            dispatch.assert_not_called()

    def test_refresh_cannot_be_a_continuation(self):
        from backend.mobster.search_gateway import parse_search
        for raw in ('q=x&kind=refresh&page=1','q=x&kind=refresh&cursor=invalid',
                    'q=x&kind=refresh&kind=video'):
            with self.assertRaises(ValueError):
                parse_search(raw)

    def test_metadata_wakeup_outlasts_demand_without_extending_or_releasing_it(self):
        from backend.mobster.video_frontier import enqueue_metadata_only, validation_delay
        self.service.public_index=True
        url='https://www.youtube.com/watch?v='+'a'*11
        with self.connect() as db:
            key,_,_=self.service.consider(db,'ocean currents',[])[1]
            enqueue(db,[URL],2,key)
            enqueue_metadata_only(db,[url],2,key)
            db.execute("""UPDATE mobster_video_crawl_source SET watch_after=now()+
                CASE WHEN origin=%s THEN interval '2 seconds' ELSE interval '29 seconds' END""",(ORIGIN,))
            self.assertEqual(self.service.progress(db,'ocean currents')[1],35)
            self.assertEqual(validation_delay(db,60,public_metadata=True),2)
            db.execute('DELETE FROM mobster_video_demand')
            self.assertIsNone(self.service.progress(db,'ocean currents')[1])
            self.assertEqual(validation_delay(db,60,public_metadata=True),29)
            self.assertEqual(validation_delay(db,60),60)
            self.assertIsNone(claim(db,public_metadata=True))
            db.execute('UPDATE mobster_video_crawl_source SET watch_allowed=false')
            self.assertEqual(validation_delay(db,60,public_metadata=True),60)

    def test_external_schedule_shares_global_hourly_budget(self):
        other = Discovery(self.connect, b'x'*32, [])
        self.addCleanup(other.close)
        with patch.object(self.service, 'start') as first, patch.object(other, 'start') as second:
            self.assertTrue(self.service.schedule_maintenance())
            self.assertTrue(self.service.wake.is_set())
            self.assertFalse(other.schedule_maintenance())
            self.assertFalse(other.wake.is_set())
            first.assert_called_once_with()
            second.assert_not_called()
            with self.connect() as db:
                self.assertTrue(db.execute("""SELECT next_at > now() FROM mobster_video_provider_budget
                    WHERE provider='scheduled-video-maintenance'""").fetchone()[0])
                db.execute("""UPDATE mobster_video_provider_budget SET next_at=now()-interval '1 second'
                    WHERE provider='scheduled-video-maintenance'""")
            self.assertTrue(other.schedule_maintenance())
            second.assert_called_once_with()

    def test_uncommitted_lookup_coalesces_and_rollback_releases_reservation(self):
        with self.connect() as first:
            ticket=self.service.consider(first,'ocean currents',[])[1]
            self.assertIsNotNone(ticket)
            with self.connect() as second:
                self.assertEqual(self.service.consider(second,'  OCEAN  currents ',[]),('discovering',None))
                self.assertIsNotNone(self.service.consider(second,'forest wildlife',[])[1])
            first.rollback()
        with self.connect() as retry:
            self.assertIsNotNone(self.service.consider(retry,'ocean currents',[])[1])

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

    def test_peer_renewal_preserves_expiry_on_failure_and_respects_cooldown(self):
        from backend.mobster.video_provider_admission import persist_peer, refresh_peer_once
        uid = '7a7a7a7a-1234-4123-8123-123456789abc'
        origin = 'https://renewal.example.org'
        url = origin+'/videos/watch/'+uid
        record = (identity(url), url, origin+'/api/v1/videos/'+uid, 'renewal.example.org',
                  'Ocean currents', origin+'/thumbnail.jpg', 180, None, None, None)
        with self.connect() as db:
            self.assertTrue(persist_peer(db, record))
            expiry, = db.execute("""UPDATE mobster_video_search_safety_review
                SET expires_at=now()+interval '1 hour' WHERE canonical_key=%s
                RETURNING expires_at""", (record[0],)).fetchone()
        calls = []
        self.assertFalse(refresh_peer_once(self.connect, verifier=lambda h: calls.append(h)))
        with self.connect() as db:
            self.assertEqual(db.execute("""SELECT expires_at FROM mobster_video_search_safety_review
                WHERE canonical_key=%s""", (record[0],)).fetchone(), (expiry,))
        self.assertFalse(refresh_peer_once(self.connect, verifier=lambda h: calls.append(h)))
        self.assertEqual(len(calls), 1)
        with self.connect() as db:
            db.execute("UPDATE mobster_video_provider_budget SET next_at=now()-interval '1 minute'")
        self.assertTrue(refresh_peer_once(self.connect, verifier=lambda _: record))
        with self.connect() as db:
            self.assertTrue(db.execute("""SELECT expires_at>%s FROM mobster_video_search_safety_review
                WHERE canonical_key=%s""", (expiry, record[0])).fetchone()[0])
            self.assertEqual(coverage(db)['general'], 1)

    def test_strict_web_admission_requires_two_signals_and_preserves_blocks(self):
        from backend.mobster.video_provider_admission import (inspect_public_watch,
            persist_screened_watch, eligible_web_screening)
        url = 'https://strict.example.org/watch/1'
        html = page(license='https://creativecommons.org/licenses/by/4.0/').replace(ORIGIN, 'https://strict.example.org')
        parser = WatchPage(url)
        parser.feed(html)
        record, rating = inspect_public_watch({'url': url}, observer=lambda *_: (parser.observation(), 2))
        self.assertEqual(rating, 'TV-G')
        self.assertIsNotNone(record)
        for provider, value in [('tavily', 'G'), ('unknown', 'TV-G'), ('google', None), ('brave', 'PG')]:
            self.assertFalse(eligible_web_screening(provider, value))
        with self.connect() as db:
            self.assertFalse(persist_screened_watch(db, record, provider='tavily', rating=rating))
            self.assertTrue(persist_screened_watch(db, record, provider='google', rating=rating))
            self.assertEqual(coverage(db)['general'], 1)
            stamp = db.execute('SELECT observed_at FROM mobster_video_search_document WHERE canonical_key=%s',
                               (record[0],)).fetchone()[0]
            apply_reviews(db, [dict(canonical_key=record[0], observed_at=stamp.isoformat(),
                                    classification='blocked')], source='test')
            self.assertFalse(persist_screened_watch(db, record, provider='brave', rating=rating))
            self.assertEqual(coverage(db)['general'], 0)

    def test_automatic_public_index_does_not_grant_general_visibility(self):
        from backend.mobster.video_provider_admission import verify_public_watch, persist_public_watch
        url = 'https://new.example.org/watch/1'
        html = page(license='https://creativecommons.org/licenses/by/4.0/').replace(ORIGIN, 'https://new.example.org')
        parser = WatchPage(url)
        parser.feed(html)
        record = verify_public_watch({'url': url}, observer=lambda *_: (parser.observation(), 2))
        self.assertIsNotNone(record)
        with self.connect() as db:
            self.assertTrue(persist_public_watch(db, record))
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_crawl_source WHERE origin=%s',
                                        ('https://new.example.org',)).fetchone(), (0,))
            self.assertEqual(coverage(db)['general'], 0)
            self.assertEqual(coverage(db)['unknown'], 1)
            stamp = db.execute('SELECT observed_at FROM mobster_video_search_document WHERE canonical_key=%s',
                               (record[0],)).fetchone()[0]
            apply_reviews(db, [dict(canonical_key=record[0], observed_at=stamp.isoformat(),
                                    classification='blocked')], source='test')
            self.assertFalse(persist_public_watch(db, record))

    def test_seek_template_never_reaches_the_frontier_or_general_index(self):
        html = page(potentialAction={'@type':'SeekToAction', 'target':URL+'?t={seek_to_second_number}',
                                     'startOffset-input':'required name=seek_to_second_number'})
        def observer(*args, **kwargs):
            return observe(*args, **kwargs, sleep=lambda _:None,
                           fetcher=lambda u,*a,**kw:b'User-agent: *' if u.endswith('robots.txt')
                           else html.encode())
        with self.connect() as db:
            enqueue(db, [URL], 2)
        self.assertTrue(run_one(self.connect, observer, public_metadata=True))
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT watch_url FROM mobster_public_video_search_document')
                             .fetchall(), [(URL,)])
            self.assertEqual(coverage(db)['general'], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_watch_job "
                                        "WHERE watch_url LIKE '%seek_to_second_number%'").fetchone(), (0,))

    def test_web_discovery_nominates_new_public_origins(self):
        url = 'https://new.example.org/watch/1'
        hit = row('Ocean currents', url, provider='candidate')
        self.service.sources = (Provider('arbitrary-web-index', lambda _: [hit], 10, web_hints=True),)
        with self.connect() as db:
            ticket = self.service.consider(db, 'ocean currents', [])[1]
        with patch('backend.mobster.video_provider_admission.inspect_public_watch',
                   return_value=(None, None)):
            self.assertEqual(self.service.discover(*ticket), 'partial')
        with self.connect() as db:
            self.assertEqual(db.execute(
                "SELECT enabled,watch_allowed,editorial_ratings,discovery_source "
                "FROM mobster_video_crawl_source WHERE origin=%s", ('https://new.example.org',)
            ).fetchone(), (True,True,False,'open-web'))
            self.assertEqual(db.execute(
                "SELECT watch_url FROM mobster_video_watch_job WHERE origin=%s", ('https://new.example.org',)
            ).fetchone(), (url,))

    def test_repeat_web_search_uses_next_links_without_moving_publisher_waits(self):
        from backend.mobster import video_discovery_providers as inputs
        from backend.mobster import video_provider_admission as admission
        # A normal first page can fill all 12 places with watch pages
        # already waiting for revalidation at this independent publisher.
        old = [ORIGIN+'/watch/old'+str(i) for i in range(12)]
        new = ['https://next.example.org/watch/'+str(i) for i in range(17)]
        ignored = 'https://blocked.example.org/watch/ocean'
        unrelated = 'https://other.example.org/watch/piano'
        with self.connect() as db:
            register(db,'https://blocked.example.org',watch=False)
            self.assertEqual(enqueue(db,old,0),12)
            db.execute("""UPDATE mobster_video_watch_job SET due=now()+interval '1 hour',
                          outcome=CASE WHEN watch_url=%s THEN 'withdrawn' ELSE 'retry' END""",(old[0],))
            before=db.execute("SELECT watch_url,due,outcome,priority FROM mobster_video_watch_job ORDER BY 1").fetchall()
        response={'ok':True,'index':'web','results':[
            {'title':'Piano music' if url==unrelated else 'Ocean currents',
             'url':url, 'snippet':'Untrusted provider text'}
            for url in [*old,unrelated,ignored,*new]]}
        with patch.dict(os.environ, {'MOBSTER_FREE_URL_DISCOVERY':'freeserp'},clear=True), \
             patch.object(inputs,'_request',return_value=response) as lookup, \
             patch.object(admission,'publisher_video_registry',return_value=[]):
            self.service.public_index=True
            self.service.sources=tuple(p for p in providers() if p.name=='freeserp')
            with self.connect() as db:
                ticket=self.service.consider(db,'ocean currents',[])[1]
            self.service.discover(*ticket)
            lookup.assert_called_once()
        with self.connect() as db:
            after=db.execute("""SELECT watch_url,due,outcome,priority FROM mobster_video_watch_job
                                WHERE watch_url=ANY(%s) ORDER BY 1""",(old,)).fetchall()
            self.assertEqual(before,after)
            promotions=db.execute("""SELECT watch_url,hint_terms FROM mobster_video_watch_job
                JOIN mobster_video_validation USING(watch_url) WHERE fingerprint=%s""",(ticket[0],)).fetchall()
            self.assertCountEqual(promotions,[(url,'ocean currents') for url in new])
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_watch_job").fetchone(),(len(old)+len(new),))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_public_video_search_document").fetchone(),(0,))

    def test_firecrawl_keeps_backups_through_lookup_and_dispatch(self):
        from backend.mobster import video_discovery_providers as inputs
        old = [ORIGIN+'/watch/old'+str(i) for i in range(12)]
        new = [ORIGIN+'/watch/new'+str(i) for i in range(8)]
        response = {'success': True, 'data': {'web': [
            {'title': 'Ocean currents', 'url': url} for url in old + new]}}
        with self.connect() as db:
            enqueue(db,old,0)
            db.execute("UPDATE mobster_video_watch_job SET due=now()+interval '1 hour',outcome='review'")
            before = db.execute("SELECT watch_url,due FROM mobster_video_watch_job ORDER BY 1").fetchall()
        with patch.dict(os.environ, {'MOBSTER_FREE_URL_DISCOVERY':'firecrawl'},clear=True), \
             patch.object(inputs, '_request', return_value=response) as lookup, \
             patch('backend.mobster.video_provider_admission.publisher_video_registry',return_value=[]):
            self.service.public_index = True
            self.service.sources = tuple(p for p in providers() if p.name=='firecrawl')
            with self.connect() as db:
                ticket = self.service.consider(db,'ocean currents')[1]
            self.service.discover(*ticket)
            lookup.assert_called_once()
        with self.connect() as db:
            tasks = db.execute("""SELECT watch_url FROM mobster_video_validation
                                  WHERE fingerprint=%s""", (ticket[0],)).fetchall()
            self.assertCountEqual([r[0] for r in tasks], new)
            self.assertEqual(db.execute("""SELECT watch_url,due FROM mobster_video_watch_job
                                           WHERE watch_url=ANY(%s) ORDER BY 1""", (old,)).fetchall(), before)
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_public_video_search_document").fetchone(), (0,))

    def test_web_refill_retains_deferred_metadata_and_deduplicates_alternatives(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        from backend.mobster.video_frontier import available_web_hints, enqueue_metadata_only
        meta='https://www.youtube.com/watch?v=abcdefghijk'
        pages=[ORIGIN+'/watch/'+str(i) for i in range(12)]
        hints=_web_shortlist([{'url':url,'title':'Ocean currents'} for url in
                              [meta,*pages,pages[-1]+'?utm_source=web']], 'ocean currents')
        self.assertEqual(len(hints.alternatives),1)
        with self.connect() as db:
            enqueue_metadata_only(db,[meta],0)
            db.execute("UPDATE mobster_video_watch_job SET due=now()+interval '1 hour',outcome='retry'")
            self.assertEqual([h['url'] for h in available_web_hints(db,hints)], [meta,*pages])
            db.execute("UPDATE mobster_video_watch_job SET outcome='withdrawn'")
            self.assertEqual([h['url'] for h in available_web_hints(db,hints)],pages)

    def test_web_refill_rotates_through_ordinary_publisher_pages(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        from backend.mobster.video_frontier import available_web_hints
        from backend.mobster.video_crawl_runner import nominate_open_web
        # Full initial set, followed by 18 relevant pages without /watch/.
        # Existing jobs have no future due date, so retries alone cannot
        # explain the additional reach on a repeated response.
        query = 'ocean currents'
        direct = [f'https://v{i}.example.org/watch/lesson' for i in range(12)]
        pages = [f'https://p{i}.example.org/programs/lesson' for i in range(18)]
        disabled = 'https://disabled.example.org/programs/lesson'
        hints = _web_shortlist([dict(title=query, url=url)
                                for url in [*direct,disabled,*pages]],query)
        self.assertEqual([r['url'] for r in hints],direct)
        with self.connect() as db:
            register(db,'https://disabled.example.org',watch=False)
            for url in direct:
                register(db,url.split('/watch/')[0],watch=True)
            for expected in (8,8,2):
                candidates = available_web_hints(db,hints)
                urls = [r['url'] for r in candidates]
                self.assertEqual(urls[:12],direct)
                self.assertEqual(len(urls),24)
                self.assertNotIn(disabled,urls)
                self.assertEqual(nominate_open_web(db,urls,metadata_evidence=True),expected)
                enqueue(db,urls,2,metadata_evidence=True)
            stored = db.execute("SELECT watch_url FROM mobster_video_watch_job")
            self.assertCountEqual([url for url, in stored],direct+pages)
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_search_document").fetchone(),(0,))

    def test_full_direct_batch_still_reaches_queued_tail_on_repeat(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        from backend.mobster.video_frontier import available_web_hints
        pages=[ORIGIN+'/watch/'+str(i) for i in range(37)]
        hints=_web_shortlist([dict(url=url,title='Ocean currents') for url in pages],'ocean currents')
        with self.connect() as db:
            for _ in range(3):
                urls=[r['url'] for r in available_web_hints(db,hints)]
                self.assertEqual(len(urls),24)
                enqueue(db,urls,2)
            self.assertCountEqual(pages,[url for url, in db.execute(
                "SELECT watch_url FROM mobster_video_watch_job")])

    def test_direct_flood_cannot_starve_new_programme_hosts(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        from backend.mobster.video_frontier import available_web_hints
        from backend.mobster.video_crawl_runner import nominate_open_web
        direct = [ORIGIN + '/watch/' + str(i) for i in range(36)]
        pages = [f'https://new{i}.example.org/programmes/lesson' for i in range(18)]
        hints = _web_shortlist([dict(title='Ocean currents', url=url)
                                for url in direct + pages], 'ocean currents', page_limit=100)
        with self.connect() as db:
            reached = set()
            for turn in range(10):
                urls = [r['url'] for r in available_web_hints(db, hints)]
                self.assertLessEqual(len(urls), 24)
                self.assertTrue(set(r['url'] for r in hints).issubset(urls))
                if turn == 0:
                    self.assertGreaterEqual(len(set(urls).intersection(pages)), 8)
                nominate_open_web(db, urls, metadata_evidence=True)
                enqueue(db, urls, 2, metadata_evidence=True)
                reached = {url for url, in db.execute('SELECT watch_url FROM mobster_video_watch_job')}
                if reached == set(direct + pages):
                    break
            self.assertEqual(reached, set(direct + pages))
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_public_video_search_document').fetchone(), (0,))

    def test_web_refill_read_failure_keeps_original_batch_and_private_diagnostics(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        urls=[ORIGIN+'/watch/'+str(i) for i in range(13)]
        hints=_web_shortlist([{'url':url,'title':'Ocean currents'} for url in urls],'ocean currents')
        self.service.public_index=True
        self.service.sources=(Provider('web',lambda _:hints,5,web_hints=True),)
        with self.connect() as db:
            ticket=self.service.consider(db,'ocean currents',[])[1]
        def broken(db, _):
            db.execute("SELECT 1/0")
        with patch('backend.mobster.video_demand.available_web_hints',side_effect=broken), \
             self.assertLogs(level='WARNING') as logs:
            self.assertEqual(self.service.discover(*ticket),'partial')
        self.assertIn('refill unavailable=DivisionByZero',str(logs.output))
        self.assertNotIn('ocean',str(logs.output))
        with self.connect() as db:
            self.assertCountEqual([r[0] for r in db.execute('SELECT watch_url FROM mobster_video_watch_job')],
                                  urls[:12])

    def test_busy_searxng_preserves_pacing_without_provider_failure(self):
        from backend.mobster import video_metasearch as meta
        with patch.dict(os.environ, {'MOBSTER_FREE_URL_DISCOVERY': 'searxng'}, clear=True), \
             patch.object(meta, 'installed', return_value=True), meta._SLOT, \
             patch('backend.mobster.video_provider_admission.publisher_video_registry', return_value=[]), \
             patch.object(meta.subprocess, 'Popen') as run:
            self.service.public_index = True
            source = next(p for p in providers(public_index=True) if p.name == 'searxng')
            self.assertGreater(source.lookup_seconds, 12)
            self.assertLess(source.lookup_seconds, 90)
            self.service.sources = (source,)
            with patch.object(self.service, 'start'):
                self.search(kind='video')
                self.service.workers.shutdown(wait=True)
            run.assert_not_called()
            with self.connect() as db:
                self.assertEqual(db.execute("""SELECT failures,next_at>now() FROM
                    mobster_video_provider_budget WHERE provider='searxng'""").fetchone(), (0, True))

    def test_searxng_only_nominates_then_publisher_verifies_for_refresh(self):
        from backend.mobster import video_discovery_providers as inputs, video_metasearch as meta
        from backend.mobster import video_provider_admission as admission
        origin = 'https://www.dailymotion.com'
        url = origin + '/video/x42yxv7'
        uid = '2cbfc0a3-ab47-4e78-895b-64a799867591'
        peer_url = 'https://video.example.org/videos/watch/' + uid
        with patch.dict(os.environ, {'MOBSTER_FREE_URL_DISCOVERY': 'searxng',
                                     'DATABASE_URL': 'secret'}, clear=True), \
             patch.object(meta, 'installed', return_value=True), \
             patch.object(inputs, 'archive_page', return_value=([], False)), \
             patch.object(admission, 'publisher_video_registry', return_value=[]), \
             patch.object(admission, 'verify_peer', return_value=None) as peer, \
             patch.object(meta.subprocess, 'Popen') as run, \
             patch.object(meta, '_reply') as reply:
            run.return_value.stdin.write.side_effect = len
            run.return_value.poll.return_value = None
            reply.return_value = json.dumps([
                ['dailymotion', url, 'Ocean currents preview'],
                ['sepiasearch', peer_url, 'Ocean currents on PeerTube'],
            ]).encode()
            self.service = Discovery(self.connect, b'x'*32, public_index=True)
            self.addCleanup(self.service.close)
            self.assertEqual([p.name for p in self.service.sources], ['searxng', 'archive'])
            with patch.object(self.service, 'start'):
                self.search('my patient record')
                self.search(kind='suggest')
                self.search(kind='refresh')
                run.assert_not_called()
                self.assertEqual(self.search(kind='video')['results'], [])
                self.service.workers.shutdown(wait=True)
                run.assert_called_once()
                run.return_value.stdin.write.assert_called_once_with(b'ocean currents\n')
                self.assertNotIn('DATABASE_URL', run.call_args.kwargs['env'])
                self.assertNotIn('ocean currents', str(run.call_args.args))
                self.assertEqual(run.call_args.kwargs['cwd'], os.path.abspath(os.sep))
                reply.assert_called_once()
                self.assertLess(meta.PROCESS_SECONDS, self.service.sources[0].lookup_seconds)
                peer.assert_called_once()
                self.assertEqual(peer.call_args.args[0]['provider_video_uuid'], uid)
                self.assertEqual(self.search(kind='refresh')['results'], [])
                with self.connect() as db:
                    self.assertEqual(set(db.execute('SELECT watch_url FROM mobster_video_watch_job')
                                         .fetchall()), {(url,), (peer_url,)})
                    db.execute('DELETE FROM mobster_video_watch_job WHERE watch_url=%s', (peer_url,))
                def verify(candidate, publisher, *, public_metadata):
                    self.assertEqual((candidate, publisher, public_metadata), (url, origin, True))
                    parser = WatchPage(url)
                    parser.feed(page().replace(URL, url).replace(ORIGIN, origin))
                    parser.close()
                    return parser.observation(), 2
                self.assertTrue(run_one(self.connect, verify, public_metadata=True))
                hits = self.search(kind='refresh')['results']
                self.assertEqual([(h['url'], h['title']) for h in hits], [(url, 'Ocean currents')])
                run.assert_called_once()

    def test_freeserp_submission_reaches_refresh_only_after_publisher_verification(self):
        from backend.mobster import video_discovery_providers as inputs
        from backend.mobster import video_provider_admission as admission

        origin = 'https://films.example.org'
        url = origin + '/watch/1'
        response = {'ok': True, 'index': 'web', 'results': [
            {'title': 'Ocean currents preview', 'url': url, 'snippet': 'Search provider text'},
            {'title': 'Ocean currents preview', 'url': url + '?utm_source=search'},
        ]}
        with patch.dict(os.environ, {'MOBSTER_FREE_URL_DISCOVERY': 'freeserp'}, clear=True), \
             patch.object(inputs, 'peertube_page', return_value=([], False)), \
             patch.object(inputs, 'archive_page', return_value=([], False)), \
             patch.object(admission, 'publisher_video_registry', return_value=[]), \
             patch.object(inputs, '_request', return_value=response) as lookup:
            # Use the same provider registry as the deployed gateway.
            self.service = Discovery(self.connect, b'x'*32, public_index=True)
            self.addCleanup(self.service.close)
            with patch.object(self.service, 'start'):
                self.search('my patient record')
                self.search(kind='suggest')
                self.search(kind='refresh')
                lookup.assert_not_called()
                self.assertEqual(self.search(kind='video')['results'], [])
                self.service.workers.shutdown(wait=True)
                lookup.assert_called_once()
                self.assertTrue(lookup.call_args.args[0].startswith('https://freeserp.ai/api.php?'))
                self.assertEqual(self.search(kind='refresh')['results'], [])
                with self.connect() as db:
                    self.assertEqual(db.execute('SELECT watch_url FROM mobster_video_watch_job')
                                     .fetchall(), [(url,)])

                def verify(candidate, publisher, *, public_metadata):
                    self.assertEqual((candidate, publisher, public_metadata), (url, origin, True))
                    parser = WatchPage(url)
                    parser.feed(page().replace(ORIGIN, origin))
                    parser.close()
                    return parser.observation(), 2

                self.assertTrue(run_one(self.connect, verify, public_metadata=True))
                hits = self.search(kind='refresh')['results']
                self.assertEqual([(h['url'], h['title']) for h in hits], [(url, 'Ocean currents')])
                self.assertNotIn('Search provider text', json.dumps(hits))
                lookup.assert_called_once()

    def test_structured_google_demand_public_path_and_no_editorial_trust(self):
        from backend.mobster.video_discovery_providers import _hints
        url = 'https://new.example.org/programs/ocean-current'
        item = {'title':'Ocean currents','link':url,'pagemap':{'videoobject':[
            {'name':'Ocean currents','duration':'PT3M'}]}}
        self.service.public_index = True
        self.service.sources = (Provider('google', lambda _:list(_hints(
            [item], 'link', structured_video=True)),10, web_hints=True),)
        html = page().replace(URL,url).replace(ORIGIN,'https://new.example.org')
        parser = WatchPage(url)
        parser.feed(html)
        observation = parser.observation()
        self.assertIsNotNone(observation)
        self.assertIsNone(observation.open_license)
        with self.connect() as db:
            ticket = self.service.consider(db,'ocean currents',[])[1]
        with patch.dict(os.environ, {'MOBSTER_WEB_STRICT_ADMISSION':'false'}), \
             patch('backend.mobster.video_provider_admission.inspect_public_watch') as direct:
            self.assertEqual(self.service.discover(*ticket), 'partial')
            direct.assert_not_called()
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_search_document").fetchone(),(0,))
        from unittest.mock import Mock
        observer = Mock(return_value=(observation,2))
        self.assertTrue(run_one(self.connect, observer))
        observer.assert_called_once_with(url,'https://new.example.org')
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_public_video_search_document WHERE watch_url=%s",(url,)).fetchone(),(1,))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_general_video_search_document WHERE watch_url=%s",(url,)).fetchone(),(0,))
            self.assertEqual(db.execute("SELECT enabled,watch_allowed,editorial_ratings FROM mobster_video_crawl_source WHERE origin=%s",('https://new.example.org',)).fetchone(),(True,True,False))
            self.assertEqual(db.execute("SELECT watch_url FROM mobster_video_watch_job WHERE watch_url=%s",(url,)).fetchone(),(url,))

    def test_public_peer_api_finds_creator_without_creating_editorial_trust(self):
        from backend.mobster import video_provider_admission as admission
        from backend.tests.test_video_provider_admission import metadata, HIT
        hit=row('Morning song',HIT['url'],provider='PeerTube')
        hit.update(HIT)
        self.service.public_index=True
        self.service.sources=(Provider('searxng',lambda _:[hit],10,web_hints=True),)
        with self.connect() as db:
            ticket=self.service.consider(db,'ocean studio')[1]
        def fetch(url,*args,**kwargs):
            if url.endswith('/robots.txt'):
                return b'User-agent: *'
            return json.dumps(metadata(name='Morning song',licence=None,
                              account={'displayName':'Ocean Studio'})).encode()
        verify=admission.verify_peer
        with patch.object(admission,'verify_peer',side_effect=lambda item,**opts:
                verify(item,fetcher=fetch,sleeper=lambda _:None,**opts)), \
             patch.object(admission,'publisher_video_registry',return_value=[]):
            self.assertEqual(self.service.discover(*ticket),'partial')
        self.assertEqual([r['url'] for r in self.search('ocean studio',kind='refresh')['results']],[hit['url']])
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_search_safety_review").fetchone(),(0,))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_general_video_search_document").fetchone(),(0,))

    def test_repeat_public_query_checks_new_catalogue_entries_in_same_two_calls(self):
        from backend.mobster import video_provider_admission as admission
        hits=[row('Ocean currents '+suffix,'https://archive.org/details/ocean-'+suffix,
                  provider='archive') for suffix in ('one','two','three','four')]
        self.service.public_index=True
        self.service.sources=(Provider('archive',lambda _:hits,10),)
        calls=[]
        def verify(hit):
            url=hit['url']
            calls.append(url)
            return (identity(url),url,'https://archive.org/metadata/'+url.split('/')[-1],
                    'archive.org',hit['title'],'https://archive.org/cover.jpg',180,None,None,None)
        with patch.object(admission,'verify_archive',side_effect=verify):
            for i in range(2):
                with self.connect() as db:
                    db.execute('DELETE FROM mobster_video_demand')
                    db.execute('DELETE FROM mobster_video_provider_budget')
                    ticket=self.service.consider(db,'ocean currents')[1]
                self.assertEqual(self.service.discover(*ticket),'partial')
                self.assertEqual(len(calls),2*(i+1))
        self.assertEqual(set(calls),{hit['url'] for hit in hits})

    def test_numbered_submission_starts_discovery_but_refresh_and_ids_stay_local(self):
        self.service.public_index=True
        seen=[]
        self.service.sources=(Provider('fixture',lambda word:seen.append(word) or [],5),)
        with patch.object(self.service,'start'):
            self.search('GTA 6',kind='refresh')
            self.search('account 1234 trailer')
            self.search('GTA 6',kind='suggest')
            self.assertEqual(seen,[])
            self.search('GTA 6')
            self.service.workers.shutdown(wait=True)
            self.assertEqual(seen,['gta 6'])
            self.search('GTA 6',kind='refresh')
            self.assertEqual(seen,['gta 6'])

    def test_disabled_catalogue_origins_are_skipped_before_publisher_verification(self):
        uid = '550e8400-e29b-41d4-a716-446655440000'
        peer = row('Ocean currents', ORIGIN+'/videos/watch/'+uid, provider='sepia')
        peer['provider_video_uuid'] = uid
        archive = row('Ocean currents','https://archive.org/details/ocean-currents',provider='archive')
        self.service.sources = (Provider('archive',lambda _:[archive],10),
                                Provider('sepia',lambda _:[peer],10))
        with self.connect() as db:
            register(db,'https://archive.org',watch=True)
            db.execute("UPDATE mobster_video_crawl_source SET enabled=false")
            ticket = self.service.consider(db,'ocean currents',[])[1]
        with patch('backend.mobster.video_provider_admission.verify_archive',return_value=None) as check_archive, \
             patch('backend.mobster.video_provider_admission.verify_peer',return_value=None) as check_peer:
            self.service.discover(*ticket)
            self.assertEqual((check_archive.call_count,check_peer.call_count),(0,0))
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_watch_job").fetchone(),(0,))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_search_document").fetchone(),(0,))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_crawl_source WHERE enabled").fetchone(),(0,))

    def test_public_lookup_overlaps_one_query_free_registry_read_and_reuses_it(self):
        from backend.mobster import video_provider_admission as admission
        started = threading.Event()
        seen = []
        def registry(url, headers):
            started.set()
            return [{'endpoints': []}]
        def web(word):
            seen.append(started.wait(1))
            return []
        self.service.public_index = True
        self.service.sources = (Provider('web', web, 10, web_hints=True),)
        with self.connect() as db:
            ticket = self.service.consider(db, 'ocean currents', [])[1]
        with patch.dict(os.environ, {'MOBSTER_FREE_URL_DISCOVERY':'web'}, clear=True), \
             patch.object(admission, '_registry_cache', (0, ())), \
             patch('backend.mobster.video_discovery_providers._request', side_effect=registry) as get:
            self.assertEqual(self.service.discover(*ticket), 'limited')
            self.assertEqual(seen, [True])
            self.assertEqual(admission.publisher_video_registry(), [{'endpoints': []}])
            get.assert_called_once_with('https://oembed.com/providers.json', {})
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_watch_job').fetchone(), (0,))

    def test_no_registry_prefetch_for_strict_unconfigured_or_saturated_discovery(self):
        self.service.public_index = True
        self.service.sources = (Provider('web', lambda _:[], 10, web_hints=True),)
        with patch('backend.mobster.video_provider_admission.publisher_video_registry') as registry:
            for word, settings, capacity in (
                    ('ocean', {}, 5),
                    ('currents', {'MOBSTER_FREE_URL_DISCOVERY':'web', 'MOBSTER_WEB_STRICT_ADMISSION':'true'}, 5),
                    ('coral', {'MOBSTER_FREE_URL_DISCOVERY':'web'}, 0)):
                with self.connect() as db:
                    db.execute('DELETE FROM mobster_video_provider_budget')
                    ticket = self.service.consider(db, word, [])[1]
                with patch.dict(os.environ, settings, clear=True), \
                     patch.object(self.service, 'slots', threading.BoundedSemaphore(capacity)):
                    self.service.discover(*ticket)
            self.service.network.shutdown(wait=True)
            registry.assert_not_called()

    def test_publisher_check_starts_while_web_lookup_is_pending(self):
        checking = threading.Event()
        def api_check(hit):
            checking.set()
            return None
        observed = []
        def web_lookup(_):
            observed.append(checking.wait(2))
            return []
        hit = row('Ocean currents','https://archive.org/details/ocean-currents',provider='archive')
        self.service.sources = (Provider('archive',lambda _:[hit],10),
                                Provider('web',web_lookup,10,web_hints=True))
        with self.connect() as db:
            ticket = self.service.consider(db,'ocean currents',[])[1]
        with patch('backend.mobster.video_provider_admission.verify_archive',side_effect=api_check):
            self.service.discover(*ticket)
        self.assertEqual(observed,[True])
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document').fetchone(), (0,))

    def test_public_metadata_indexing_counts_as_discovery_progress(self):
        url = 'https://archive.org/details/ocean-currents'
        hit = row('Ocean currents', url, provider='archive')
        record = (identity(url), url, url, 'archive.org', 'Ocean currents',
                  'https://archive.org/services/img/ocean-currents',
                  180, None, None, None)
        self.service.sources = (Provider('archive', lambda _: [hit], 10),)
        with self.connect() as db:
            ticket = self.service.consider(db, 'ocean currents', [])[1]
        with patch('backend.mobster.video_provider_admission.verify_archive', return_value=record):
            self.assertEqual(self.service.discover(*ticket), 'partial')
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT state FROM mobster_video_demand').fetchone(), ('partial',))
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_public_video_search_document').fetchone(), (1,))
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_general_video_search_document').fetchone(), (0,))
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_watch_job').fetchone(), (0,))

    def test_demand_renewal_is_fenced_and_expiry_returns_explicit_state(self):
        with self.connect() as db:
            ticket = self.service.consider(db, 'ocean currents', [])[1]
            key, generation, query = ticket
            db.execute("UPDATE mobster_video_demand SET expires_at=now()+interval '1 second'")
        self.assertTrue(self.service.renew(key, generation))
        with self.connect() as db:
            self.assertTrue(db.execute(
                "SELECT expires_at>now()+interval '60 seconds' FROM mobster_video_demand"
            ).fetchone()[0])
            db.execute("UPDATE mobster_video_demand SET expires_at=now()-interval '1 second'")
        self.assertFalse(self.service.renew(key, generation))
        with self.connect() as db:
            replacement = self.service.consider(db, query, [])[1]
        self.assertNotEqual(replacement[1], generation)
        self.assertFalse(self.service.renew(key, generation))
        self.assertTrue(self.service.renew(key, replacement[1]))

    def test_successful_provider_without_candidates_is_limited(self):
        self.service.sources = (Provider('empty', lambda _: [], 10),)
        with self.connect() as db:
            ticket = self.service.consider(db, 'ocean currents', [])[1]
        self.service.discover(*ticket)
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT state FROM mobster_video_demand').fetchone(), ('limited',))
            self.assertEqual(coverage(db)['general'], 0)

    def test_second_submitted_query_uses_next_shared_slot_without_a_new_search(self):
        self.service.sources = (Provider('web', lambda q: self.calls.append(q) or [], 5, web_hints=True),)
        with self.connect() as db:
            ticket = self.service.consider(db, 'ocean currents', [])[1]
            db.execute("""INSERT INTO mobster_video_provider_budget(provider,next_at)
                          VALUES ('web', now()+interval '350 milliseconds')""")
        self.assertEqual(self.service.discover(*ticket), 'limited')
        self.assertEqual(self.calls, ['ocean currents'])
        with self.connect() as db:
            self.assertTrue(db.execute("""SELECT next_at>now() FROM mobster_video_provider_budget
                                            WHERE provider='web'""").fetchone()[0])
            self.assertIsNone(self.service.consider(db, 'Ocean Currents', [])[1])

    def test_no_short_retry_after_failure_cancellation_or_replaced_demand(self):
        self.service.sources = (Provider('web', lambda _: [], 5, web_hints=True),)
        with self.connect() as db:
            ticket = self.service.consider(db, 'ocean currents', [])[1]
            db.execute("""INSERT INTO mobster_video_provider_budget(provider,next_at,failures)
                          VALUES ('web',now()+interval '4 seconds',1)""")
        with patch.object(self.service.stopping,'wait') as wait:
            self.assertEqual(self.service.reserve_inputs(*ticket[:2]),[])
            wait.assert_not_called()
            with self.connect() as db:
                db.execute("UPDATE mobster_video_provider_budget SET failures=0,next_at=now()+interval '1 hour'")
            self.assertEqual(self.service.reserve_inputs(*ticket[:2]),[])
            wait.assert_not_called()
            with self.connect() as db:
                db.execute("UPDATE mobster_video_provider_budget SET next_at=now()+interval '4 seconds'")
            wait.return_value=True
            self.assertEqual(self.service.reserve_inputs(*ticket[:2]),[])
            wait.assert_called_once()
            def replaced(_):
                with self.connect() as db:
                    db.execute("DELETE FROM mobster_video_demand")
                    db.execute("UPDATE mobster_video_provider_budget SET next_at=now()-interval '1 second'")
                return False
            wait.side_effect=replaced
            self.assertEqual(self.service.reserve_inputs(*ticket[:2]),[])
            with self.connect() as db:
                self.assertTrue(db.execute("SELECT next_at<now() FROM mobster_video_provider_budget").fetchone()[0])

    def test_existing_index_discovers_new_origins_automatically(self):
        from backend.mobster.video_crawl_runner import nominate_indexed_origins
        from backend.mobster.crawled_video_snapshot import import_snapshot
        from datetime import datetime, timezone
        fresh = 'https://fresh.example.org'
        disabled = 'https://disabled.example.org'
        stamp = datetime.now(timezone.utc)
        with self.connect() as db:
            register(db, disabled, watch=True)
            db.execute("UPDATE mobster_video_crawl_source SET enabled=false WHERE origin=%s",
                       (disabled,))
            docs = []
            for origin in (fresh, disabled, ORIGIN):
                url = origin + '/watch/2'
                docs.append((identity(url), url, url, origin[8:], 'Ocean currents',
                             origin+'/picture.jpg', 180, None, None, None, stamp))
            import_snapshot(db, docs)
            self.assertEqual(nominate_indexed_origins(db), 1)
            self.assertEqual(nominate_indexed_origins(db), 0)
            self.assertEqual(db.execute(
                "SELECT enabled,watch_allowed,editorial_ratings,discovery_source "
                "FROM mobster_video_crawl_source WHERE origin=%s",(fresh,)
            ).fetchone(),(True,True,False,'open-web'))
            self.assertFalse(db.execute(
                "SELECT enabled FROM mobster_video_crawl_source WHERE origin=%s",(disabled,)
            ).fetchone()[0])

    def test_open_web_origin_nomination_preserves_operator_decisions(self):
        from backend.mobster.video_crawl_runner import nominate_open_web
        fresh = 'https://fresh.example.org'
        disabled = 'https://disabled.example.org'
        with self.connect() as db:
            register(db, disabled, watch=True)
            db.execute("UPDATE mobster_video_crawl_source SET enabled=false WHERE origin=%s",
                       (disabled,))
            urls = [fresh+'/watch/1', fresh+'/watch/2', disabled+'/watch/1', URL,
                    'https://www.youtube.com/watch?v=abcdefghijk',
                    'https://127.0.0.1/watch/1']
            self.assertEqual(nominate_open_web(db, urls), 1)
            self.assertEqual(nominate_open_web(db, urls), 0)
            actual = {origin: (enabled, watch, editorial, source)
                      for origin, enabled, watch, editorial, source in db.execute(
                "SELECT origin,enabled,watch_allowed,editorial_ratings,discovery_source FROM mobster_video_crawl_source")}
            self.assertEqual(actual, {
                ORIGIN: (True, True, True, 'operator'),
                disabled: (False, True, False, 'operator'),
                fresh: (True, True, False, 'open-web')})
            self.assertEqual(enqueue(db, [fresh+'/watch/1', disabled+'/watch/1'], 0), 1)
            self.assertEqual(coverage(db)['general'], 0)

    def test_geography_questions_require_both_subjects_and_the_relation(self):
        from backend.mobster.video_search import topic_query
        from backend.mobster.video_index import search_index
        from backend.mobster.video_provider_admission import persist_public_watch
        from backend.mobster.video_discovery_providers import lookup_phrase
        cases = [
            ('Why do Glaciers Carve Out U-Shaped Valleys and Hanging Valleys Form Waterfalls?',
             ['ग्लेशियर घाटियाँ कैसे बनाते हैं','گلیشیئر وادیاں کیسے بناتے ہیں',
              'how do glaciers shape valleys']),
            ('How rivers carve canyons',
             ['नदियाँ कैन्यन कैसे बनाती हैं','دریا کینین کیسے بناتے ہیں',
              'how do rivers shape canyons'])]
        # A valley is a broader term. Never substitute it for a canyon.
        titles=[case[0] for case in cases]+['Glaciers and valleys','River valleys form',
                                             'Glaciers and U-shaped valleys',
                                             'Glaciers carve canyons','A new shape for an artist']
        with self.connect() as db:
            for i,title in enumerate(titles):
                u=ORIGIN+'/watch/'+str(i)
                persist_public_watch(db,(identity(u),u,u,'media.example.org',title,
                                        ORIGIN+'/cover.jpg',120,None,None,None,None))
            for title,queries in cases:
                for query in queries:
                    with self.subTest(query=query):
                        rows,_=search_index(db,query,0,10,public_index=True)
                        self.assertEqual([r['title'] for r in rank(query,rows)],[title])
                        self.assertEqual(lookup_phrase(query),query)
                        others=[{'title':t,'url':ORIGIN+'/watch/'+str(i)}
                                for i,t in enumerate(titles) if t!=title]
                        keys={identity(x['url']) for x in others}
                        self.assertFalse(rank(query, others, semantic_keys=keys))
                        if not query.isascii():
                            self.assertEqual(topic_query(query+'؟'),topic_query(query))
        for q in ('आकार कैसे बनाते हैं','वे गीत कैसे बनाते हैं','नदियाँ 2026 कैसे बनाती हैं',
                  'وہ فلم کیسے بناتے ہیں'):
            self.assertEqual(topic_query(q),q)

    def test_mixed_how_to_requires_the_named_subject_even_with_typo_or_semantic_recall(self):
        from backend.mobster.video_search import topic_query
        from backend.mobster.video_index import search_index
        from backend.mobster.video_provider_admission import persist_public_watch
        titles=['Python Tips & Tricks: Multiple Ways to Reverse a List or String',
                'PHP list reverse','Python list sort','Java list reverse',
                'Blender render settings','Maya render settings']
        queries=[('python में list reverse कैसे करें',0),('pyhton की list reverse कैसे करें',0),
                 ('python میں list reverse کیسے کریں',0),('blender में render settings कैसे करें',4),
                 ('blender کی render settings کیسے کریں',4)]
        with self.connect() as db:
            for n,title in enumerate(titles):
                url=ORIGIN+'/watch/'+str(n)
                persist_public_watch(db,(identity(url),url,url,'media.example.org',title,
                                        ORIGIN+'/cover.jpg',120,None,None,None,None))
            for query,expected in queries:
                with self.subTest(query=query):
                    rows,_=search_index(db,query,0,10,public_index=True)
                    self.assertEqual([r['title'] for r in rank(query,rows)],[titles[expected]])
                    self.assertEqual(lookup_phrase(query),query)
                    distractors=[row(t,ORIGIN+'/watch/'+str(i),provider='Index')
                                 for i,t in enumerate(titles) if i!=expected]
                    self.assertFalse(rank(query,distractors))
                    self.assertFalse(rank(query,distractors,
                        semantic_keys={identity(r['url']) for r in distractors}))
        for original in ('python में 2026 reverse कैसे करें','वो काम कैसे करें',
                         'यह कैसे करें','how to reverse','python में list reverse'):
            self.assertEqual(topic_query(original),original)
        self.assertIsNone(lookup_phrase('how to fix a blurry phone camera'))
        self.assertIsNone(lookup_phrase('my phone में camera reset कैसे करें'))
        clip=row('Suits - Mike and Harvey Scene 1.06 "That was amazing"',URL,provider='Index')
        self.assertFalse(rank('Suits S01E06',[clip],semantic_keys={identity(URL)}))

    def test_natural_question_topic_matches_retrieval_and_ranking(self):
        from backend.mobster.video_search import topic_query
        from backend.mobster.video_index import search_index
        from backend.mobster.video_provider_admission import persist_public_watch
        query='how do glaciers shape valleys'
        self.service.public_index=True
        self.assertEqual(topic_query(query),'glaciers shape valleys')
        self.assertEqual(topic_query('How do you do'),'How do you do')
        self.assertEqual(topic_query('how do glaciers shape valleys 2025'),'how do glaciers shape valleys 2025')
        origin='https://public.example.org'
        names=('How do resident opinions shape community programs',
               'Glaciers shape valleys','How do glaciers shape valleys','Glacier processes')
        with self.connect() as db:
            for i,title in enumerate(names):
                url=origin+'/watch/'+str(i)
                description='How glaciers shape valleys over time' if i==3 else None
                record=(identity(url),url,url,'public.example.org',title,
                        origin+'/cover.jpg',180,None,None,None,description)
                persist_public_watch(db,record)
            rows,_=search_index(db,query,0,10,public_index=True)
            ranked=rank(query,rows)
            self.assertEqual(ranked[0]['title'],names[2])
            self.assertEqual({r['title'] for r in ranked},set(names[1:]))
        self.assertFalse(rank(query,[row(names[0],origin+'/watch/0',provider='candidate')]))
        with patch.object(self.service,'start'):
            result=self.search(query)
            self.assertEqual({r['title'] for r in result['results']},set(names[1:]))

    def test_public_metadata_search_without_positive_review(self):
        from backend.mobster.video_index import search_index
        from backend.mobster.crawled_video_snapshot import import_snapshot
        from datetime import datetime, timezone
        origin = 'https://public.example.org'
        url = origin + '/watch/1'
        stamp = datetime.now(timezone.utc)
        with self.connect() as db:
            import_snapshot(db, [(identity(url), url, url, 'public.example.org',
                                  'Ocean currents', origin+'/picture.jpg', 180,
                                  None, None, None, stamp)])
            rows, _ = search_index(db, 'ocean currents', 0, 10, public_index=True)
            self.assertEqual([r['url'] for r in rows], [url])
            self.assertEqual(search_index(db, 'ocean currents', 0, 10, safe_only=True)[0], [])
            self.assertEqual(coverage(db)['general'], 0)
            register(db, origin, watch=True)
            db.execute("UPDATE mobster_video_crawl_source SET enabled=false WHERE origin=%s", (origin,))
            self.assertEqual(search_index(db, 'ocean currents', 0, 10, public_index=True)[0], [])
            db.execute("UPDATE mobster_video_crawl_source SET enabled=true WHERE origin=%s", (origin,))
            apply_reviews(db, [dict(canonical_key=identity(url), observed_at=stamp.isoformat(),
                                    classification='blocked')], source='test')
            self.assertEqual(search_index(db, 'ocean currents', 0, 10, public_index=True)[0], [])

    def test_readiness_tracks_existing_validation_without_exposing_urls(self):
        from backend.mobster.video_safety_review import admission_readiness
        from backend.mobster.crawled_video_snapshot import import_snapshot
        from datetime import datetime, timezone
        with self.connect() as db:
            import_snapshot(db, [(identity(URL), URL, URL, 'media.example.org',
                                  'Ocean currents', ORIGIN+'/picture.jpg', 180,
                                  None, None, None, datetime.now(timezone.utc))])
            self.assertEqual(admission_readiness(db)['validation_not_queued'], 1)
            enqueue(db, [URL], 2)
            self.assertEqual(admission_readiness(db)['awaiting_valid_evidence'], 1)
            finish(db, claim(db), parse(page()), 2)
            report = admission_readiness(db)
            self.assertEqual(report['visible'], 1)
            self.assertEqual(sum(report.values()), 1)
            db.execute("UPDATE mobster_video_crawl_source SET editorial_ratings=false")
            self.assertEqual(admission_readiness(db)['editorial_grant_missing'], 1)

    def test_verified_api_backfill_waits_for_revisit_and_never_defers_existing_work(self):
        from backend.mobster.video_frontier import enqueue_indexed
        from backend.mobster.video_provider_admission import persist_public_watch
        with self.connect() as db:
            record=(identity(URL),URL,ORIGIN+'/api/1',ORIGIN[8:],'Ocean currents',
                    ORIGIN+'/cover.jpg',180,None,None,None)
            self.assertTrue(persist_public_watch(db,record))
            self.assertEqual(enqueue_indexed(db),0)
            self.assertIsNone(claim(db,public_metadata=True))
            self.assertEqual(db.execute("""SELECT due=observed_at+interval '1 day',outcome
                FROM mobster_video_watch_job JOIN mobster_video_search_document USING(watch_url)""").fetchone(),
                (True,'review'))
            db.execute('UPDATE mobster_video_watch_job SET due=now()')
            self.assertTrue(persist_public_watch(db,record))
            self.assertEqual(enqueue(db,[URL],2),1)
            self.assertEqual(claim(db,public_metadata=True)[0],URL)

    def test_snapshot_backfill_fair_and_requires_origin_grants(self):
        from backend.mobster.video_frontier import enqueue_indexed
        from backend.mobster.crawled_video_snapshot import import_snapshot
        from datetime import datetime, timezone
        second = 'https://second.example.org'
        disabled = 'https://disabled.example.org'
        unknown = 'https://unknown.example.org'
        stamp = datetime.now(timezone.utc)
        def record(origin, suffix):
            url = origin + '/watch/' + str(suffix)
            return (identity(url), url, url, origin[8:], 'Ocean currents',
                    origin+'/picture.jpg', 180, None, None, None, stamp)
        with self.connect() as db:
            register(db, second, watch=True, ratings=True)
            register(db, disabled, watch=True)
            db.execute("UPDATE mobster_video_crawl_source SET enabled=false WHERE origin=%s",
                       (disabled,))
            docs = [record(ORIGIN, i) for i in range(40)]
            docs += [record(origin, 1) for origin in (second, disabled, unknown)]
            import_snapshot(db, docs)
            self.assertEqual(enqueue_indexed(db), 24)
            origins = dict(db.execute("SELECT origin,count(*) FROM mobster_video_watch_job GROUP BY origin"))
            self.assertEqual(origins, {ORIGIN:23, second:1})
            self.assertEqual(coverage(db)['general'], 0)
            self.assertEqual(enqueue_indexed(db), 17)
            self.assertEqual(enqueue_indexed(db), 0)
            self.assertEqual(coverage(db)['general'], 0)

    def test_indexed_metadata_backfills_nonstandard_video_url(self):
        from backend.mobster.video_frontier import enqueue_indexed
        from backend.mobster.crawled_video_snapshot import import_snapshot
        from datetime import datetime, timezone
        url = ORIGIN+'/programs/ocean-current'
        with self.connect() as db:
            self.assertEqual(enqueue(db, [url], 2), 0)
            import_snapshot(db, [(identity(url), url, url, ORIGIN[8:], 'Ocean currents',
                                  ORIGIN+'/picture.jpg', 180, None, None, None,
                                  datetime.now(timezone.utc))])
            self.assertEqual(enqueue_indexed(db), 1)
            self.assertEqual(db.execute("SELECT watch_url FROM mobster_video_watch_job").fetchone(), (url,))

    def test_existing_origins_do_not_starve_new_discovery(self):
        from backend.mobster.video_crawl_runner import nominate_open_web
        origins = ['https://fixture'+str(i)+'.example.org' for i in range(18)]
        urls = [origin+'/watch/one' for origin in origins]
        with self.connect() as db:
            for origin in origins[:9]:
                register(db, origin, watch=True)
            db.execute("UPDATE mobster_video_crawl_source SET enabled=false WHERE origin=%s",
                       (origins[0],))
            self.assertEqual(nominate_open_web(db, urls), 8)
            self.assertEqual(nominate_open_web(db, urls), 1)
            self.assertEqual(nominate_open_web(db, urls), 0)
            self.assertFalse(db.execute("SELECT enabled FROM mobster_video_crawl_source WHERE origin=%s",
                                        (origins[0],)).fetchone()[0])

    def test_unregistered_hints_do_not_starve_watch_queue(self):
        urls = ['https://unregistered.example.org/watch/'+str(i) for i in range(30)]
        with self.connect() as db:
            self.assertEqual(enqueue(db, [*urls, URL], 2), 1)
            self.assertEqual(db.execute("SELECT watch_url FROM mobster_video_watch_job").fetchone(), (URL,))

    def test_public_engine_pages_keep_thirty_candidates_through_the_queue(self):
        from backend.mobster.video_metasearch import parse_leads
        sites = [f'https://node{i}.example.org' for i in range(2)]
        data = [['dailymotion','https://www.dailymotion.com/video/x'+str(100000+i),
                 'Ocean currents'] for i in range(20)]
        for i in range(10):
            data.append(['sepiasearch', sites[i%2]+'/videos/watch/00000000-1111-2222-3333-'+str(100000000000+i),
                         'Ocean currents'])
        hits=parse_leads(json.dumps(data).encode())
        self.assertEqual(len(hits),30)
        with self.assertRaises(ValueError):
            parse_leads(json.dumps(data+data[:1]).encode())
        self.service.public_index=True
        self.service.sources=(Provider('external-web',lambda _:hits,10,web_hints=True),)
        with self.connect() as db:
            ticket=self.service.consider(db,'ocean currents')[1]
        self.service.discover(*ticket)
        with self.connect() as db:
            jobs={r[0] for r in db.execute('SELECT watch_url FROM mobster_video_validation')}
            self.assertEqual(jobs,{d[1] for d in data})
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_public_video_search_document').fetchone(),(0,))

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
        with patch.object(self.service, 'start'), patch.object(self.service.workers, 'submit') as submit:
            for query in ('my patient record', 'मेरा वीडियो', 'वीडियो मेरी'):
                self.assertEqual(self.search(query)['discovery'], 'limited')
                self.assertEqual(self.search(query,kind='refresh')['discovery'], 'limited')
            submit.assert_not_called()
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_demand').fetchone(), (0,))
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_provider_budget').fetchone(), (0,))
        self.assertFalse(self.calls)

    def test_inconclusive_recrawl_preserves_existing_public_metadata(self):
        from backend.mobster.video_index import search_index
        with self.connect() as db:
            enqueue(db, [URL], 2)
            finish(db, claim(db), parse(page()), 2)
            stamp = db.execute("SELECT observed_at FROM mobster_video_search_document").fetchone()[0]
            db.execute("UPDATE mobster_video_watch_job SET due=now()")
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()")
        def inconclusive(*_):
            raise ValueError('watch evidence inconclusive')
        self.assertTrue(run_one(self.connect, inconclusive))
        with self.connect() as db:
            self.assertEqual(db.execute(
                "SELECT admission_kind,observed_at FROM mobster_video_search_document"
            ).fetchone(), ('primary_watch', stamp))
            self.assertEqual(len(search_index(db,'ocean currents',0,10,public_index=True)[0]), 1)
            self.assertEqual(db.execute("SELECT outcome FROM mobster_video_watch_job WHERE watch_url=%s",(URL,)).fetchone(), ('retry',))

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

    def test_home_resumes_persisted_work_even_if_first_scan_fails(self):
        # Commit a background job before this process receives any search.
        with self.connect() as db:
            self.assertEqual(enqueue(db,[URL],0),1)
        committed=threading.Event()
        def process(connect):
            accepted=run_one(connect,lambda *_:(parse(page().split('<a ',1)[0]),60))
            if accepted:
                committed.set()
            return accepted
        def home(env, start):
            start('200 OK',[])
            return [b'{}']
        gateway=SearchGateway(home,enabled=True,safe_only=True,discovery=self.service)
        def deliver(_):
            return b''.join(gateway({'PATH_INFO':'/feed','REQUEST_METHOD':'GET'},lambda *a:None))
        with patch.object(self.service,'scan',side_effect=TimeoutError('private URL')) as scan, \
             patch('backend.mobster.video_demand.run_one',new=process), \
             patch.object(self.service,'dispatch') as dispatch, self.assertLogs(level='WARNING') as logs:
            try:
                with ThreadPoolExecutor(8) as pool:
                    self.assertEqual(list(pool.map(deliver,range(16))),[b'{}']*16)
                self.assertTrue(committed.wait(3))
                scan.assert_called_once_with()
                dispatch.assert_not_called()
            finally:
                self.service.close()
        self.assertIn('stage=scan error=TimeoutError',str(logs.output))
        self.assertNotIn('private URL',str(logs.output))
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT watch_url FROM mobster_public_video_search_document').fetchall(),[(URL,)])
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_demand').fetchone(),(0,))

    def test_two_dispatchers_drain_shared_backlog_without_duplicate_or_overlapping_fetches(self):
        # Exercise the real maintenance loops and independent connections.
        # Only network observations and unrelated scheduled scans are local.
        from backend.mobster.video_watch import Observation
        origins = [f'https://node{i}.example.org' for i in range(12)]
        urls = [f'{origin}/watch/{n}' for origin in origins for n in range(6)]
        with self.connect() as db:
            for origin in origins:
                register(db, origin, watch=True)
            for offset in range(0, len(urls), 24):
                self.assertEqual(enqueue(db,urls[offset:offset+24],1),24)
        gate = threading.Barrier(6, timeout=10)
        lock = threading.Lock()
        active, overlap, seen = set(), [], []
        def observe_local(url, origin):
            with lock:
                if origin in active:
                    overlap.append(origin)
                active.add(origin)
                seen.append(url)
                first_wave = len(seen) <= gate.parties
            try:
                if first_wave:
                    gate.wait()
                return Observation('Ocean currents '+url.rsplit('/',1)[1],
                                   origin+'/thumb.jpg',180,None,(),None),0
            finally:
                with lock:
                    active.discard(origin)
        def process(connect):
            return run_one(connect, observe_local)
        peer = Discovery(self.connect, b'x'*32, [])
        with patch.object(self.service,'scan'), patch.object(peer,'scan'), \
             patch('backend.mobster.video_demand.run_one',new=process):
            try:
                self.service.start()
                peer.start()
                limit = time.monotonic()+20
                while time.monotonic() < limit:
                    with self.connect() as db:
                        completed = db.execute("""SELECT count(*) FROM mobster_video_watch_job
                            WHERE outcome='review' AND lease_id IS NULL""").fetchone()[0]
                    if completed == len(urls):
                        break
                    time.sleep(.05)
            finally:
                self.service.close()
                peer.close()
        self.assertFalse(gate.broken)
        self.assertEqual(overlap,[])
        self.assertCountEqual(seen,urls)
        self.assertEqual(completed,len(urls))
        with self.connect() as db:
            self.assertEqual(db.execute("""SELECT count(*),count(DISTINCT domain)
                FROM mobster_public_video_search_document""").fetchone(),(len(urls),len(origins)))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_general_video_search_document").fetchone(),(0,))

    def test_archived_topic_survives_duplicate_link_into_the_real_pending_queue(self):
        import gzip
        from backend.mobster.video_open_web import discover_once
        from backend.tests.test_video_snapshot_hints import record
        source = 'https://news.example.org/'
        page = 'https://publisher.example.org/watch/one'
        doc = json.loads(record(page))
        html = doc['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
        html['Head'] = {'Title':'Coastal erosion'}
        samples = {'page':json.dumps(doc).encode()+b'\n',
                   'link':record(source,[{'path':'A@/href','url':page,'text':'Click here'}])}
        def reader(url, limit):
            return gzip.compress(samples[url.rsplit('/',1)[1]])
        with patch('backend.mobster.video_snapshot_hints.choose_wat_paths', return_value=('page','link')):
            self.assertEqual(discover_once(self.connect,reader=reader,public_metadata=True), 1)
        with self.connect() as db:
            ticket = self.service.consider(db, 'coastal erosion', [])[1]
        self.assertEqual(self.service.prioritize(*ticket), 1)
        with self.connect() as db:
            self.assertEqual(db.execute("""SELECT j.watch_url,j.hint_terms,j.priority
                FROM mobster_video_watch_job j JOIN mobster_video_validation v USING(watch_url)
                WHERE v.fingerprint=%s""",(ticket[0],)).fetchall(), [(page,'coastal erosion',2)])
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document').fetchone(), (0,))

    def test_same_pending_titles_do_not_use_both_validation_shortlists(self):
        origins = ['https://pending%d.example.org' % i for i in range(24)]
        with self.connect() as db:
            for origin in origins:
                register(db, origin, watch=True)
            import_documents(db, [(identity(o+'/watch/1'),o+'/watch/1',o,o[8:],'Ocean currents',
                                   o+'/picture.jpg',180,None,None,None) for o in origins])
            db.execute("""INSERT INTO mobster_video_watch_job(watch_url,origin,hint_terms,due)
                          SELECT origin||'/watch/1',origin,'ocean currents',now()-interval '1 hour'
                          FROM mobster_video_crawl_source WHERE origin=ANY(%s)""", (origins,))
            enqueue(db,[URL],0,hint_titles={URL:'Ocean currents'})
            ticket = self.service.consider(db, 'ocean currents', [])[1]
            other = self.service.consider(db, 'currents ocean', [])[1]
        for current in (ticket, other):
            with self.subTest(query=current[2]):
                self.assertEqual(self.service.prioritize(*current), 25)
                with self.connect() as db:
                    self.assertEqual(db.execute("""SELECT count(*),count(*) FILTER(WHERE watch_url=%s)
                        FROM mobster_video_validation WHERE fingerprint=%s""",(URL,current[0])).fetchone(),
                        (25,1))
                    self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_watch_job").fetchone(),(25,))
                    self.assertEqual(coverage(db)['general'], 0)

    def test_demand_promotes_ready_hint_before_a_full_batch_of_busy_publishers(self):
        origins = ['https://busy%d.example.org' % i for i in range(25)]
        with self.connect() as db:
            for origin in origins:
                register(db, origin, watch=True)
            db.execute("""UPDATE mobster_video_crawl_source SET watch_after=now()+interval '90 seconds'
                          WHERE origin=ANY(%s)""", (origins[:12],))
            db.execute("""INSERT INTO mobster_video_watch_job(watch_url,origin,hint_terms,due)
                          SELECT origin||'/watch/1',origin,'ocean currents',now()-interval '1 hour'
                          FROM mobster_video_crawl_source WHERE origin=ANY(%s)""", (origins,))
            db.execute("""UPDATE mobster_video_watch_job SET lease_id=gen_random_uuid(),
                          lease_until=now()+interval '1 minute' WHERE origin=ANY(%s)""", (origins[12:],))
            enqueue(db, [URL], 0, hint_titles={URL: 'Ocean currents'})
            ticket = self.service.consider(db, 'ocean currents', [])[1]
        self.assertEqual(self.service.prioritize(*ticket), 24)
        with self.connect() as db:
            self.assertEqual(db.execute("""SELECT priority FROM mobster_video_watch_job j
                JOIN mobster_video_validation v USING(watch_url) WHERE v.fingerprint=%s AND watch_url=%s""",
                (ticket[0], URL)).fetchone(), (2,))
            self.assertEqual(claim(db)[0], URL)
            self.assertIsNone(claim(db))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_search_document").fetchone(), (0,))

    def test_demand_interleaves_origins_before_capping_a_large_matching_backlog(self):
        second = 'https://new.example.org'
        disabled = 'https://disabled.example.org'
        other = second + '/watch/ocean'
        future = second + '/watch/later'
        with self.connect() as db:
            register(db, second, watch=True)
            register(db, disabled, watch=True)
            db.execute('UPDATE mobster_video_crawl_source SET enabled=false WHERE origin=%s',(disabled,))
            db.execute("""INSERT INTO mobster_video_watch_job(watch_url,origin,hint_terms,due)
                SELECT %s || '/watch/' || n, %s, 'ocean currents', now()-interval '2 hours'
                FROM generate_series(1,2000) n""",(ORIGIN,ORIGIN))
            db.execute("""INSERT INTO mobster_video_watch_job(watch_url,origin,hint_terms,due)
                VALUES (%s,%s,'ocean currents',now()),(%s,%s,'ocean currents',now()+interval '1 day'),
                       (%s,%s,'ocean currents',now()-interval '1 day'),
                       (%s,%s,'forest trail',now()-interval '1 day')""",
                (other,second,future,second,disabled+'/watch/disabled',disabled,second+'/watch/unrelated',second))
            ticket = self.service.consider(db, 'ocean currents', [])[1]
        self.assertEqual(self.service.prioritize(*ticket),24)
        with self.connect() as db:
            picked = db.execute("""SELECT j.origin,count(*) FROM mobster_video_validation v
                JOIN mobster_video_watch_job j USING(watch_url)
                WHERE v.fingerprint=%s GROUP BY j.origin""",(ticket[0],)).fetchall()
            self.assertEqual(dict(picked),{ORIGIN:23, second:1})
            self.assertEqual(db.execute("SELECT watch_url FROM mobster_video_watch_job WHERE origin=%s AND priority=2",
                                        (second,)).fetchall(),[(other,)])
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_search_document").fetchone(),(0,))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_watch_job").fetchone(),(2004,))

    def test_counted_equipment_matches_a_pending_hint_and_only_a_verified_title(self):
        from backend.mobster.video_watch import Observation
        from backend.mobster.video_discovery_providers import lookup_phrase
        query='how to record a podcast with two microphones'
        title='How to record a podcast with two mics'
        wrong=ORIGIN+'/watch/other'
        self.assertEqual(lookup_phrase(query),query)
        with self.connect() as db:
            enqueue(db,[URL,wrong],0,hint_titles={URL:title,wrong:'Record a podcast with one mic'})
            ticket=self.service.consider(db,query,[])[1]
        self.service.public_index=True
        self.assertEqual(self.service.prioritize(*ticket),1)
        with patch.object(self.service,'dispatch') as dispatch:
            self.assertEqual(self.search(query,kind='refresh')['results'],[])
            observation=Observation(title,ORIGIN+'/thumb.jpg',180,None,(),None)
            self.assertTrue(run_one(self.connect,lambda *_:(observation,2)))
            self.assertEqual([item['url'] for item in self.search(query,kind='refresh')['results']],[URL])
            self.assertEqual(self.search(query.replace('two','three'),kind='refresh')['results'],[])
            dispatch.assert_not_called()

    def test_counted_equipment_connectors_reach_pending_and_verified_search(self):
        from backend.mobster.video_watch import Observation
        query = 'how to light an interview with one lamp'
        title = 'How to Film an Interview using only ONE Light'
        wrong = ORIGIN+'/watch/other'
        self.service.public_index = True
        with self.connect() as db:
            enqueue(db,[URL,wrong],0,hint_titles={URL:title,wrong:'Interview using two lights'})
            ticket = self.service.consider(db,query,[])[1]
        self.assertEqual(self.service.prioritize(*ticket),1)
        with patch.object(self.service,'dispatch') as dispatch:
            self.assertEqual(self.search(query,kind='refresh')['results'],[])
            observation = Observation(title,ORIGIN+'/thumb.jpg',180,None,(),None)
            self.assertTrue(run_one(self.connect,lambda *_:(observation,2)))
            self.assertEqual([r['url'] for r in self.search(query,kind='refresh')['results']],[URL])
            for alternate in ('two lamps','one camera','one microphone'):
                self.assertEqual(self.search(query.replace('one lamp',alternate),kind='refresh')['results'],[])
            dispatch.assert_not_called()

    def test_multilingual_hints_use_the_same_concepts_before_and_after_verification(self):
        from backend.mobster.video_watch import Observation
        second = ORIGIN+'/watch/2'
        other = ORIGIN+'/watch/3'
        title = 'Jazz exercise for guitar students - fingerstyle lesson'
        with self.connect() as db:
            enqueue(db,[URL,second,other],0,hint_titles={
                URL:title,second:'Python tutorial in Hindi',other:'Jazz piano lesson'})
            ticket = self.service.consider(db,'जैज़ गिटार सीखें',[])[1]
        self.service.public_index = True
        self.assertEqual(self.service.prioritize(*ticket),1)
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT watch_url FROM mobster_video_validation').fetchall(),[(URL,)])
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document').fetchone(),(0,))
        observation = Observation(title,ORIGIN+'/thumb.jpg',180,None,(),None)
        self.assertTrue(run_one(self.connect,lambda *_:(observation,2)))
        with patch.object(self.service,'dispatch') as dispatch:
            for query in ('जैज़ गिटार सीखें','جاز گٹار سیکھیں','jazz गिटार lesson'):
                results = self.search(query,kind='refresh')['results']
                self.assertEqual([item['url'] for item in results],[URL])
            self.assertEqual(self.search('जैज़ पियानो सीखें',kind='refresh')['results'],[])
            dispatch.assert_not_called()

    def test_query_promotes_independent_archive_hints_without_catalogues(self):
        import gzip
        from backend.mobster.video_open_web import discover_once
        from backend.mobster.video_snapshot_hints import CATALOGUE
        from backend.tests.test_video_snapshot_hints import record
        new = 'https://unseen.example.org/programs/episode'
        unrelated = 'https://second.example.org/watch/other'
        doc = json.loads(record(new))
        html = doc['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
        html['Head'] = {'Title':'Ocean currents', 'Metas':[
            {'property':'og:type','content':'video.other'},
            {'property':'og:video','content':'https://unseen.example.org/player/1'},
            {'property':'og:image','content':'https://unseen.example.org/thumb.jpg'}]}
        path = 'crawl-data/CC-MAIN-2026-47/segments/1234.0/wat/CC-MAIN-test.wat.gz'
        def reader(url, limit):
            if url == CATALOGUE:
                return json.dumps([{'id':'CC-MAIN-2026-47'}]).encode()
            if url.endswith('/wat.paths.gz'):
                return gzip.compress((path+'\n').encode())
            return gzip.compress(json.dumps(doc).encode()+b'\n'+record(unrelated))
        self.assertEqual(discover_once(self.connect, reader=reader),2)
        self.service.sources = ()
        self.service.public_index = True
        with patch.object(self.service, 'start'):
            first = self.search()
            self.assertEqual(first['results'],[])
            self.service.workers.shutdown(wait=True)
            with self.connect() as db:
                rows = dict(db.execute('SELECT watch_url,priority FROM mobster_video_watch_job').fetchall())
                self.assertEqual(rows, {new:2,unrelated:0})
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document').fetchone(),(0,))
            parser = WatchPage(new)
            parser.feed(page().replace(URL,new).replace(ORIGIN,'https://unseen.example.org'))
            parser.close()
            observation = parser.observation()
            self.assertIsNotNone(observation)
            self.assertTrue(run_one(self.connect,lambda *_:(observation,2)))
            self.assertEqual([r['url'] for r in self.search()['results']], [new])

    def test_demand_landing_page_hops_once_without_serving_parent(self):
        child = 'https://another.example.org/watch/lesson'
        def inspect(url, origin):
            link = child if url == URL else 'https://third.example.org/watch/other'
            html = f'<a href="{link}">Ocean currents</a><a rel="nofollow" href="{link}2">Hidden</a>'
            return observe(url, origin, fetcher=lambda u,*a,**kw:
                b'User-agent: *' if u.endswith('robots.txt') else html.encode(), sleep=lambda _:None)
        with self.connect() as db:
            key,_,_ = self.service.consider(db,'ocean currents',[])[1]
            enqueue(db,[URL],2,key)
        self.assertTrue(run_one(self.connect,inspect))
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT watch_url FROM mobster_video_validation').fetchall(),[(child,)])
        self.assertTrue(run_one(self.connect,inspect))
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_watch_job').fetchone(),(2,))
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document').fetchone(),(0,))

    def test_related_links_give_another_publisher_a_turn_before_repeated_navigation(self):
        other='https://other.example.org/watch/different'
        declared='https://vimeo.com/321'
        first=ORIGIN+'/watch/focus'
        html='<head><meta name="twitter:player" content="https://player.vimeo.com/video/321"></head>'
        html+=f'<a href="{first}">Ocean currents</a>'
        html+=''.join(f'<a href="/watch/menu{i}">More</a>' for i in range(7))
        html+=f'<a href="{other}">Interview</a>'
        def inspect(url,origin,*,public_metadata=False):
            return observe(url,origin,fetcher=lambda u,*a,**kw:
                b'User-agent: *' if u.endswith('robots.txt') else html.encode(),
                sleep=lambda _:None, public_metadata=public_metadata)
        with self.connect() as db:
            key=self.service.consider(db,'ocean currents',[])[1][0]
            enqueue(db,[URL],2,key,hint_titles={URL:'Ocean currents'})
        with patch('backend.mobster.video_provider_admission.publisher_video_registry',return_value=[]):
            self.assertTrue(run_one(self.connect,inspect,public_metadata=True))
        with self.connect() as db:
            urls=[r[0] for r in db.execute("""SELECT watch_url FROM mobster_video_watch_job
                WHERE priority=1 ORDER BY due,watch_url""")]
            self.assertEqual(urls[:3],[first,declared,other])
            self.assertLessEqual(len(urls),6)
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document').fetchone(),(0,))

    def test_document_discovery_expands_to_verified_children_not_document(self):
        from backend.mobster.video_discovery_providers import _hints
        parent='https://news.example.org/articles/ocean-currents'
        first='https://independent-one.example.org/programmes/ocean'
        second='https://independent-two.example.org/watch/ocean'
        hidden='https://hidden.example.org/watch/one'
        self.service.public_index=True
        self.service.sources=(Provider('general-web',lambda _:list(_hints(
            [{'title':'Ocean currents article','url':parent}],'url',public_web_pages=True)),
            10,web_hints=True),)
        with self.connect() as db:
            ticket=self.service.consider(db,'ocean currents',[])[1]
        self.assertEqual(self.service.discover(*ticket),'partial')
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT watch_url FROM mobster_video_watch_job').fetchall(),[(parent,)])
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document').fetchone(),(0,))
        calls=[]
        def inspect(url,origin,*,public_metadata=False):
            if url==parent:
                metadata={'@type':'Article','headline':'Ocean currents','video':{
                    '@type':'VideoObject','name':'Ocean currents','url':first,
                    'embedUrl':'https://player.example.org/embed/one'}}
                html='<script type="application/ld+json">'+json.dumps(metadata)+'</script>'
                html+=f'<a href="{second}">Ocean currents</a><a rel="nofollow" href="{hidden}">Hidden</a>'
            else:
                html=page().replace(URL,url).replace(ORIGIN,origin)
            def get(u,*args,**kwargs):
                calls.append(u)
                return b'User-agent: *' if u.endswith('/robots.txt') else html.encode()
            return observe(url,origin,fetcher=get,sleep=lambda _:None,public_metadata=public_metadata)
        self.assertTrue(run_one(self.connect,inspect,public_metadata=True))
        self.assertEqual(calls,['https://news.example.org/robots.txt',parent])
        with self.connect() as db:
            self.assertEqual({u for u, in db.execute('SELECT watch_url FROM mobster_video_validation')},{first,second})
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document').fetchone(),(0,))
            self.assertEqual(db.execute('SELECT outcome FROM mobster_video_watch_job WHERE watch_url=%s',(parent,)).fetchone(),('withdrawn',))
        for _ in (first,second):
            self.assertTrue(run_one(self.connect,inspect,public_metadata=True))
        with self.connect() as db:
            self.assertEqual({u for u, in db.execute('SELECT watch_url FROM mobster_public_video_search_document')},{first,second})
            self.assertIsNone(db.execute('SELECT 1 FROM mobster_video_search_document WHERE watch_url=%s',(parent,)).fetchone())
            self.assertIsNone(db.execute('SELECT 1 FROM mobster_video_watch_job WHERE watch_url=%s',(hidden,)).fetchone())
        with patch.object(self.service,'start'):
            self.assertEqual({r['url'] for r in self.search()['results']},{first,second})

    def test_discovered_document_routes_metadata_only_child_without_html_scraping(self):
        from backend.mobster.video_discovery_providers import _hints
        parent='https://education.example.org/articles/ocean-currents'
        origin='https://www.youtube.com'
        child=origin+'/watch?v=abcdefghijk'
        endpoint=origin+'/oembed'
        nofollow=origin+'/watch?v=12345678901'
        self.service.public_index=True
        self.service.sources=(Provider('general-web',lambda _:list(_hints(
            [{'title':'Ocean currents resource','url':parent}],'url',public_web_pages=True)),
            10,web_hints=True),)
        with self.connect() as db:
            ticket=self.service.consider(db,'ocean currents',[])[1]
        self.assertEqual(self.service.discover(*ticket),'partial')
        html=f'<a href="{child}&amp;utm_source=example">Ocean currents video</a>'
        html+=f'<a rel="nofollow" href="{nofollow}">Ocean currents</a>'
        calls=[]
        def inspect(url,source,*,public_metadata=False):
            def get(u,*args,**kwargs):
                calls.append(u)
                return b'User-agent: *' if u.endswith('/robots.txt') else html.encode()
            return observe(url,source,fetcher=get,sleep=lambda _:None,public_metadata=public_metadata)
        record=(identity(child),child,endpoint,'www.youtube.com','Ocean currents',
                origin+'/cover.jpg',180,None,None,None,None)
        registry=[{'endpoints':[{'schemes':[origin+'/watch*'],'url':endpoint}]}]
        with patch('backend.mobster.video_provider_admission.publisher_video_registry',return_value=registry), \
             patch('backend.mobster.video_provider_admission.verify_video_response',return_value=record) as verify:
            self.assertTrue(run_one(self.connect,inspect,public_metadata=True))
            verify.assert_not_called()
            with self.connect() as db:
                self.assertIsNotNone(db.execute('SELECT 1 FROM mobster_video_watch_job WHERE watch_url=%s',(child,)).fetchone())
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_public_video_search_document').fetchone(),(0,))
            self.assertTrue(run_one(self.connect,inspect,public_metadata=True))
            verify.assert_called_once_with(child,endpoint,withdrawal_errors=True)
        self.assertEqual(calls,['https://education.example.org/robots.txt',parent])
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT watch_url FROM mobster_public_video_search_document').fetchall(),[(child,)])
            self.assertEqual({u for u, in db.execute('SELECT watch_url FROM mobster_video_watch_job')},{parent,child})
            self.assertIsNone(db.execute('SELECT 1 FROM mobster_video_search_document WHERE watch_url=%s',(parent,)).fetchone())
        with patch.object(self.service,'start'):
            self.assertEqual([r['url'] for r in self.search('ocean currents')['results']],[child])

    def test_public_permanent_move_survives_without_active_demand(self):
        from backend.mobster.video_frontier import expand_demand_links
        from backend.mobster.video_watch import PermanentWatchMove
        destination = 'https://moved.example.org/watch/lesson'
        with self.connect() as db:
            key = self.service.consider(db, 'ocean currents')[1][0]
            enqueue(db, [URL], 2, key)
            db.execute("UPDATE mobster_video_demand SET expires_at=now()-interval '1 second'")
            job = claim(db, public_metadata=True)
        self.assertTrue(expand_demand_links(self.connect, job,
            PermanentWatchMove(destination, 0), public_metadata=True))
        with self.connect() as db:
            self.assertEqual(db.execute(
                "SELECT priority, outcome FROM mobster_video_watch_job WHERE watch_url=%s",
                (destination,)).fetchone(), (0, None))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_validation").fetchone(), (0,))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_search_document").fetchone(), (0,))
            self.assertEqual(db.execute(
                "SELECT enabled, watch_allowed, editorial_ratings FROM mobster_video_crawl_source WHERE origin=%s",
                ('https://moved.example.org',)).fetchone(), (True, True, False))
            self.assertEqual(claim(db, public_metadata=True)[0], destination)

    def test_background_permanent_move_respects_disabled_origin(self):
        from backend.mobster.video_frontier import expand_demand_links
        from backend.mobster.video_watch import PermanentWatchMove
        destination = 'https://disabled.example.org/watch/lesson'
        with self.connect() as db:
            db.execute("INSERT INTO mobster_video_crawl_source(origin,enabled,watch_allowed) VALUES (%s,false,false)",
                       ('https://disabled.example.org',))
            enqueue(db, [URL], 0)
            job = claim(db, public_metadata=True)
        self.assertTrue(expand_demand_links(self.connect, job,
            PermanentWatchMove(destination, 0), public_metadata=True))
        with self.connect() as db:
            self.assertIsNone(db.execute(
                "SELECT 1 FROM mobster_video_watch_job WHERE watch_url=%s",
                (destination,)).fetchone())
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_search_document").fetchone(), (0,))

    def test_late_embed_link_lives_until_demand_expiry_without_extending_it(self):
        from backend.mobster.video_frontier import expand_demand_links
        from backend.mobster.video_watch import DiscoveryLanding
        url='https://www.youtube.com/watch?v=abcdefghijk'
        for expired in (True,False):
            with self.connect() as db:
                key=self.service.consider(db,'late music' if expired else 'later music')[1][0]
                parent=ORIGIN+'/watch/show'+str(expired)
                enqueue(db,[parent],2,key)
                db.execute("UPDATE mobster_video_validation SET deadline=now()-interval '5 seconds'")
                if expired:
                    db.execute("UPDATE mobster_video_demand SET expires_at=now()-interval '1 second'")
                expiry=db.execute('SELECT expires_at FROM mobster_video_demand WHERE fingerprint=%s',(key,)).fetchone()
                job=claim(db,public_metadata=True)
                self.assertEqual(job[0],parent)
            page=WatchPage(parent)
            page.feed('<iframe data-litespeed-src="https://www.youtube.com/embed/abcdefghijk?feature=oembed"></iframe>')
            self.assertTrue(expand_demand_links(self.connect,job,DiscoveryLanding(page,0),public_metadata=True))
            with self.connect() as db:
                self.assertEqual(db.execute('SELECT expires_at FROM mobster_video_demand WHERE fingerprint=%s',(key,)).fetchone(),expiry)
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_watch_job WHERE watch_url=%s',(url,)).fetchone(),(int(not expired),))
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_public_video_search_document').fetchone(),(0,))

    def test_ready_untried_direct_links_precede_old_failed_pages_without_resetting_waits(self):
        with self.connect() as db:
            key=self.service.consider(db,'tour concerts')[1][0]
            older=ORIGIN+'/watch/older'
            enqueue(db,[older,URL],2,key)
            db.execute("UPDATE mobster_video_watch_job SET outcome='retry',due=now()-interval '4 hours' WHERE watch_url=%s",(older,))
            with db.transaction(force_rollback=True):
                self.assertEqual(claim(db,public_metadata=True)[0],URL)
            db.execute("UPDATE mobster_video_watch_job SET due=now()+interval '1 hour' WHERE watch_url=%s",(URL,))
            self.assertEqual(claim(db,public_metadata=True)[0],older)

    def test_discovered_embed_routes_metadata_only_watch_without_player_fetch(self):
        from backend.mobster.video_discovery_providers import _hints
        parent='https://education.example.org/articles/ocean-currents'
        origin='https://www.youtube.com'
        child=origin+'/watch?v=abcdefghijk'
        endpoint=origin+'/oembed'
        self.service.public_index=True
        self.service.sources=(Provider('general-web',lambda _:list(_hints(
            [{'title':'Ocean currents resource','url':parent}],'url',public_web_pages=True)),
            10,web_hints=True),)
        with self.connect() as db:
            ticket=self.service.consider(db,'ocean currents',[])[1]
        self.assertEqual(self.service.discover(*ticket),'partial')
        html='<iframe src="https://www.youtube-nocookie.com/embed/abcdefghijk?rel=0" title="Ocean currents"></iframe>'
        html+='<iframe rel="nofollow" src="https://www.youtube.com/embed/12345678901"></iframe>'
        html+='<iframe src="https://www.youtube.com/embed/12345678901?token=private"></iframe>'
        calls=[]
        def inspect(url,source,*,public_metadata=False):
            def get(u,*args,**kwargs):
                calls.append(u)
                return b'User-agent: *' if u.endswith('/robots.txt') else html.encode()
            return observe(url,source,fetcher=get,sleep=lambda _:None,public_metadata=public_metadata)
        record=(identity(child),child,endpoint,'www.youtube.com','Ocean currents',
                origin+'/cover.jpg',180,None,None,None,None)
        registry=[{'endpoints':[{'schemes':[origin+'/watch*'],'url':endpoint}]}]
        with patch('backend.mobster.video_provider_admission.publisher_video_registry',return_value=registry), \
             patch('backend.mobster.video_provider_admission.verify_video_response',return_value=record) as verify:
            self.assertTrue(run_one(self.connect,inspect,public_metadata=True))
            verify.assert_not_called()
            with self.connect() as db:
                self.assertIsNotNone(db.execute('SELECT 1 FROM mobster_video_watch_job WHERE watch_url=%s',(child,)).fetchone())
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_public_video_search_document').fetchone(),(0,))
            self.assertTrue(run_one(self.connect,inspect,public_metadata=True))
            verify.assert_called_once_with(child,endpoint,withdrawal_errors=True)
        self.assertEqual(calls,['https://education.example.org/robots.txt',parent])
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT watch_url FROM mobster_public_video_search_document').fetchall(),[(child,)])
            self.assertEqual({u for u, in db.execute('SELECT watch_url FROM mobster_video_watch_job')},{parent,child})
            self.assertIsNone(db.execute('SELECT 1 FROM mobster_video_search_document WHERE watch_url=%s',(parent,)).fetchone())
        with patch.object(self.service,'start'):
            self.assertEqual([r['url'] for r in self.search('ocean currents')['results']],[child])

    def test_weak_web_titles_discover_publishers_without_becoming_results(self):
        from backend.mobster.video_discovery_providers import _hints
        from backend.mobster.video_demand import discovery_candidates
        query = 'independent animated short films'
        hosts = ['https://festival.example.org','https://studio.example.org']
        urls = [host+'/programs/one' for host in hosts]
        # Neither external title is sufficient to serve for this query.
        items = [{'title':'Festival programme','url':urls[0]},
                 {'title':'More from the festival','url':hosts[0]+'/programs/two'},
                 {'title':'Studio catalogue','url':urls[1]}]
        hints = list(_hints(items,'url',public_web_pages=True))
        self.assertEqual(rank(query,hints),[])
        self.assertEqual({hit['url'] for hit in discovery_candidates(query,hints,expand=True)},
                         set(urls))
        self.assertEqual(discovery_candidates(query,hints,expand=False),[])
        self.service.public_index = True
        self.service.sources = (Provider('general-web',lambda _:hints,10,web_hints=True),)
        with self.connect() as db:
            ticket = self.service.consider(db,query,[])[1]
        self.assertEqual(self.service.discover(*ticket),'partial')
        with self.connect() as db:
            self.assertEqual({u for u, in db.execute("SELECT watch_url FROM mobster_video_watch_job")},set(urls))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_public_video_search_document").fetchone(),(0,))
        def inspect(url,origin):
            html = page(name='Independent animated short films: Festival screening').replace(URL,url).replace(ORIGIN,origin)
            parser = WatchPage(url)
            parser.feed(html)
            return parser.observation(),2
        for _ in urls:
            self.assertTrue(run_one(self.connect,inspect))
        with patch.object(self.service,'start'):
            result = self.search(query)
            self.assertEqual({r['url'] for r in result['results']},set(urls))
            self.assertTrue(all('Festival screening' in r['title'] for r in result['results']))

    def test_publisher_metadata_fallback_uses_existing_durable_queue(self):
        from backend.mobster.video_discovery_providers import _hints
        hosts = ['https://unlisted-one.example.org','https://unlisted-two.example.org']
        urls = [host+'/programs/ocean' for host in hosts]
        items = [{'title':'Ocean currents','url':url} for url in urls]
        self.service.public_index = True
        self.service.sources = (Provider('independent-web',lambda _:list(
            _hints(items,'url',public_web_pages=True)),10,web_hints=True),)
        with self.connect() as db:
            ticket = self.service.consider(db,'ocean currents',[])[1]
        self.assertEqual(self.service.discover(*ticket),'partial')
        def inspect(url,origin,*,public_metadata=False):
            endpoint = origin+'/oembed'
            if origin == hosts[0]:
                html = (f'<link rel="canonical" href="{url}">'
                        '<meta property="og:type" content="video.other">'
                        '<meta property="og:title" content="Ocean currents">'
                        f'<meta property="og:image" content="{origin}/photo.jpg">'
                        f'<meta property="og:video" content="{origin}/player/one">')
            else:
                html = f'<link rel="canonical" href="{url}">'
            def fetcher(u,*args,**kwargs):
                if u.endswith('/robots.txt'):
                    return b'User-agent: *'
                if u == url:
                    return html.encode()
                self.assertTrue(u.startswith(endpoint+'?'))
                return json.dumps(dict(type='video',version='1.0',title='Ocean currents',
                    width=800,height=600,thumbnail_url=origin+'/photo.jpg',
                    html='<iframe></iframe>')).encode()
            with patch('backend.mobster.video_provider_admission.publisher_video_registry',
                       return_value=[{'endpoints':[{'schemes':[origin+'/programs/*'],'url':endpoint}]}]):
                return observe(url,origin,fetcher=fetcher,sleep=lambda _:None,
                               public_metadata=public_metadata)
        for _ in urls:
            self.assertTrue(run_one(self.connect,inspect,public_metadata=True))
        with self.connect() as db:
            self.assertEqual(db.execute("""SELECT watch_url,publisher_sitemap,duration_seconds
                FROM mobster_video_search_document WHERE watch_url IN
                (SELECT watch_url FROM mobster_public_video_search_document) ORDER BY watch_url""").fetchall(),
                [(urls[0],urls[0],None),(urls[1],hosts[1]+'/oembed',None)])
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_general_video_search_document").fetchone(),(0,))
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_watch_job WHERE outcome='review'").fetchone(),(2,))
        with patch.object(self.service,'start'):
            self.assertEqual({r['url'] for r in self.search()['results']},set(urls))

    def test_verified_oembed_creator_retrieves_video_with_unrelated_title(self):
        from backend.mobster.video_provider_admission import verify_video_response, persist_public_watch
        self.service.public_index=True
        query='Ocean Band'
        payload=dict(type='video',version='1.0',title='A day on tour',author_name=query,
                     width=800,height=600,thumbnail_url=ORIGIN+'/tour.jpg',
                     author_url='https://profile.example.org/not-a-hint',html='<iframe></iframe>')
        def verify():
            return verify_video_response(URL,ORIGIN+'/oembed',
                fetcher=lambda *args,**kw:json.dumps(payload).encode(),
                sleeper=lambda _:None,policy=(lambda _:True,[],2))
        with self.connect() as db:
            self.assertTrue(persist_public_watch(db,verify()))
        result=self.search(query,kind='refresh')['results']
        self.assertEqual([r['url'] for r in result],[URL])
        self.assertEqual(result[0]['title'],payload['title'])
        self.assertNotIn('_publisher_description',repr(result))
        self.assertNotIn('profile.example.org',repr(result))
        payload.update(description='Filmed outdoors')
        self.assertIn(query,verify()[10])
        self.assertIn('Filmed outdoors',verify()[10])
        for invalid in (None,3,'Z'*161,'https://profile.example.org/', 'name\x00name'):
            payload['author_name']=invalid
            self.assertEqual(verify()[10],'Filmed outdoors')
        payload['author_name']='New publisher'
        with self.connect() as db:
            self.assertTrue(persist_public_watch(db,verify()))
        self.assertEqual(self.search(query,kind='refresh')['results'],[])
        self.assertEqual(len(self.search('new publisher',kind='refresh')['results']),1)

    def test_exact_publisher_credit_reaches_first_page_among_many_title_mentions(self):
        from backend.mobster.video_provider_admission import persist_public_watch
        from backend.mobster.video_index import search_index, verified_discoveries
        self.service.public_index=True
        query='Ocean Band'
        official='https://video.example.org/watch/tour'
        exact=ORIGIN+'/watch/exact'
        ordinary=ORIGIN+'/watch/story'
        other=ORIGIN+'/watch/different-artist'
        with self.connect() as db:
            def insert(url,title,source,description=None):
                host=url.split('/')[2]
                self.assertTrue(persist_public_watch(db,(identity(url),url,source,host,title,
                    'https://'+host+'/cover.jpg',180,None,None,None,description)))
            for i in range(24):
                url=ORIGIN+'/watch/mention'+str(i)
                insert(url,'Ocean Band interview '+str(i),url)
            insert(exact,query,exact)
            insert(official,'Tour diary','https://video.example.org/oembed','Ocean Band\nParis')
            insert(ordinary,'A documentary',ordinary,query)
            insert(other,'A different group',ORIGIN+'/oembed','Ocean Band Orchestra')
            first,more=search_index(db,query,0,5,public_index=True)
            self.assertTrue(more)
            self.assertIn(official,[r['url'] for r in first])
            self.assertNotIn(other,[r['url'] for r in first])
            pages=first[:]
            for i in range(1,6):
                pages.extend(search_index(db,query,i,5,public_index=True)[0])
            self.assertEqual((len(pages),len({r['url'] for r in pages})),(28,28))
            live=verified_discoveries(db,[identity(u) for u in (ordinary,other,official,exact)])
            for values in (pages,live):
                ordered=rank(query,values)
                self.assertEqual(ordered[0]['url'],exact)
                self.assertIn(official,[r['url'] for r in ordered[:3]])
                self.assertTrue(all(r['relevance_tier']<60 for r in ordered if r['url'] in (ordinary,other)))
                self.assertNotIn('_publisher_',repr(ordered))
        result=self.search('ocean band',kind='refresh',limit=5)
        self.assertIn(official,[r['url'] for r in result['results'][:3]])
        self.assertNotIn('Paris',repr(result))
        self.assertNotIn('_publisher_',repr(result))

    def test_publisher_head_context_reaches_the_index_only_after_verification(self):
        self.service.public_index=True
        query='submarine canyon habitats'
        with self.connect() as db:
            enqueue(db,[URL],2,hint_titles={URL:'Unverified provider summary'})
        html=('<head><meta property="og:title" content="Ocean currents">'
              '<meta property="og:description" content="Submarine canyon habitats"></head>'+page())
        def inspect(u,o,*,public_metadata=False):
            return observe(u,o,fetcher=lambda target,*a,**kw:
                b'User-agent: *' if target.endswith('/robots.txt') else html.encode(),
                sleep=lambda _:None,public_metadata=public_metadata)
        with patch.object(self.service,'dispatch') as dispatch:
            self.assertEqual(self.search(query,kind='refresh')['results'],[])
            self.assertTrue(run_one(self.connect,inspect,public_metadata=True))
            results=self.search(query,kind='refresh')['results']
            self.assertEqual([r['url'] for r in results],[URL])
            self.assertNotIn('_publisher_description',results[0])
            self.assertEqual(self.search('unverified provider summary',kind='refresh')['results'],[])
            dispatch.assert_not_called()

    def test_verified_publisher_description_reaches_existing_context_search(self):
        from backend.mobster.video_discovery_providers import _hints
        from backend.mobster.video_index import search_index
        origin='https://documentary-publisher.example.org'
        url=origin+'/programme/one'
        query='marine biology lectures'
        supplied='Marine biology lectures unrelated hintword'
        self.service.public_index=True
        self.service.sources=(Provider('general-web',lambda _:list(_hints(
            [{'title':supplied,'url':url}],'url',public_web_pages=True)),10,web_hints=True),)
        with self.connect() as db:
            ticket=self.service.consider(db,query,[])[1]
        self.assertEqual(self.service.discover(*ticket),'partial')
        description='Marine biology lectures about ocean ecosystems.'
        def inspect(u,o,*,public_metadata=False):
            self.assertEqual((u,o),(url,origin))
            obj={'@type':'VideoObject','mainEntityOfPage':url,'name':'Life beneath the waves',
                 'thumbnailUrl':origin+'/cover.jpg','embedUrl':origin+'/player/one',
                 'description':description}
            html=('<script type="application/ld+json">'+json.dumps(obj)+'</script>').encode()
            return observe(u,o,fetcher=lambda target,*a,**kw:
                b'User-agent: *' if target.endswith('/robots.txt') else html,
                sleep=lambda _:None,public_metadata=public_metadata)
        self.assertTrue(run_one(self.connect,inspect,public_metadata=True))
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT video_description FROM mobster_video_search_document WHERE watch_url=%s',(url,)).fetchone(),(description,))
            rows,_=search_index(db,query,0,10,public_index=True)
            self.assertEqual([x['title'] for x in rank(query,rows)],['Life beneath the waves'])
            rows,_=search_index(db,'unrelated hintword',0,10,public_index=True)
            self.assertEqual(rank('unrelated hintword',rows),[])
        with patch.object(self.service,'start'):
            result=self.search(query)
            self.assertEqual([x['url'] for x in result['results']],[url])
            self.assertNotIn('_publisher_description',result['results'][0])

    def test_direct_public_api_retains_verified_video_not_weak_search_title(self):
        from backend.mobster.video_index import search_index
        url='https://www.youtube.com/watch?v=abcdefghijk'
        origin='https://www.youtube.com'
        endpoint=origin+'/oembed'
        description='Marine biology lectures about ocean ecosystems.'
        query='independent animated short films'
        record=(identity(url),url,endpoint,'www.youtube.com','Life beneath the waves',
                origin+'/cover.jpg',180,None,None,None,description)
        self.service.public_index=True
        self.service.sources=(Provider('general-web',lambda _:[
            row('Independent animated short films',url,provider='untrusted')],10,web_hints=True),)
        with self.connect() as db:
            key,generation,phrase=self.service.consider(db,query,[])[1]
        with patch('backend.mobster.video_provider_admission.publisher_video_registry',
                   return_value=[{'endpoints':[{'schemes':[origin+'/watch*'],'url':endpoint}]}]), \
             patch('backend.mobster.video_provider_admission.verify_video_response',return_value=record) as verify:
            self.assertEqual(self.service.discover(key,generation,phrase),'partial')
            verify.assert_not_called()
            self.assertTrue(run_one(self.connect,public_metadata=True))
            verify.assert_called_once_with(url,endpoint,withdrawal_errors=True)
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT video_description FROM mobster_video_search_document WHERE watch_url=%s',(url,)).fetchone(),(description,))
            wrong,_=search_index(db,query,0,10,public_index=True)
            self.assertEqual(rank(query,wrong),[])
            correct='marine biology lectures'
            rows,_=search_index(db,correct,0,10,public_index=True)
            self.assertEqual([r['url'] for r in rank(correct,rows)],[url])

    def test_primary_nomination_for_next_topic_precedes_prior_topic_backlog(self):
        from backend.mobster.video_frontier import enqueue_metadata_only
        host='https://www.youtube.com'
        one,two,three,four=[host+'/watch?v='+c*11 for c in 'abcf']
        with self.connect() as db:
            old=self.service.consider(db,'ocean currents',[])[1][0]
            new=self.service.consider(db,'planet formation',[])[1][0]
            enqueue_metadata_only(db,[one,two],2,old)
            enqueue_metadata_only(db,[three],2,old)
            enqueue_metadata_only(db,[four],2,new)
            self.assertEqual(dict(db.execute('SELECT watch_url,priority FROM mobster_video_watch_job')),
                             {one:2, two:1, three:1, four:2})
            db.execute('DELETE FROM mobster_video_demand')
            db.execute("UPDATE mobster_video_watch_job SET due=now()+interval '1 day' WHERE watch_url=%s",(one,))
            self.assertEqual(claim(db,public_metadata=True)[0],four)
            self.assertIsNone(claim(db,public_metadata=True))
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_watch_job').fetchone(),(4,))

    def test_retained_metadata_shares_one_lead_with_index_and_next_topic_gets_a_turn(self):
        from backend.mobster.video_frontier import enqueue_metadata_only
        host = 'https://www.youtube.com'
        first, second, hint, newer = [host+'/watch?v='+c*11 for c in 'abcf']
        self.service.public_index = True
        with self.connect() as db:
            enqueue_metadata_only(db,[hint],0,hint_titles={hint:'Ocean currents'})
            import_documents(db, [(identity(u),u,host,'www.youtube.com','Ocean currents',
                                   host+'/picture.jpg',180,None,None,None) for u in (first,second)])
            ticket = self.service.consider(db,'ocean currents',[])[1]
        self.assertEqual(self.service.prioritize(*ticket),3)
        with self.connect() as db:
            priorities = dict(db.execute('SELECT watch_url,priority FROM mobster_video_watch_job'))
            self.assertEqual(sorted(priorities.values()),[1,1,2])
            self.assertEqual(priorities[hint],1)
            # Let the first publisher slot finish and both validation windows pass.
            db.execute("UPDATE mobster_video_watch_job SET due=now()+interval '1 day' WHERE priority=2")
            key = self.service.consider(db,'planet formation',[])[1][0]
            enqueue_metadata_only(db,[newer],2,key)
            db.execute('DELETE FROM mobster_video_demand')
            self.assertEqual(claim(db,public_metadata=True)[0],newer)
            self.assertIsNone(claim(db,public_metadata=True))

    def test_strict_promotion_only_links_jobs_its_workers_can_claim(self):
        from backend.mobster.video_frontier import enqueue_metadata_only
        host = 'https://www.youtube.com'
        indexed, hint = [host+'/watch?v='+c*11 for c in 'ab']
        self.service.public_index = True
        with self.connect() as db:
            enqueue_metadata_only(db,[hint],0,hint_titles={hint:'Ocean currents'})
            import_documents(db, [(identity(indexed),indexed,host,'www.youtube.com','Ocean currents',
                                   host+'/picture.jpg',180,None,None,None)])
            enqueue(db,[URL],0,hint_titles={URL:'Ocean currents'})
            ticket = self.service.consider(db,'ocean currents',[])[1]
        with patch.dict(os.environ, MOBSTER_WEB_STRICT_ADMISSION='true'):
            self.assertEqual(self.service.prioritize(*ticket),1)
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT watch_url FROM mobster_video_validation').fetchall(),[(URL,)])
            self.assertEqual(claim(db)[0],URL)
            self.assertIsNone(claim(db))
            self.assertEqual(claim(db,public_metadata=True)[0],hint)

    def test_public_completion_preserves_publisher_turn_only_for_pending_checks(self):
        self.service.public_index=True
        with self.connect() as db:
            pending, empty, expired=[self.service.consider(db,q)[1] for q in
                                     ('ocean currents','wind energy','canyon lake')]
            enqueue(db,[URL],2,pending[0])
            enqueue(db,[URL],2,expired[0])
            db.execute("UPDATE mobster_video_demand SET expires_at=now()-interval '1 second' WHERE fingerprint=%s",
                       (expired[0],))
        for ticket in (pending,empty,expired):
            self.service.done(*ticket[:2],'partial')
        with self.connect() as db:
            left=dict(db.execute('SELECT fingerprint,extract(epoch from expires_at-now()) FROM mobster_video_demand'))
            self.assertGreater(left[pending[0]],80)
            self.assertLessEqual(left[pending[0]],90)
            self.assertLessEqual(left[empty[0]],30)
            self.assertLess(left[expired[0]],0)
            self.assertIsNone(self.service.consider(db,'ocean currents')[1])

    def test_single_declared_video_can_be_rediscovered_by_public_page_terms(self):
        from backend.mobster.video_frontier import expand_demand_links
        from backend.mobster.video_watch import DiscoveryLanding
        self.service.public_index=True
        child='https://www.youtube.com/watch?v=abcdefghijk'
        unrelated='https://www.youtube.com/watch?v=12345678901'
        with self.connect() as db:
            key=self.service.consider(db,'ocean currents backstage')[1][0]
            enqueue(db,[URL],2,key,hint_titles={URL:'Ocean Currents interviews'})
            job=claim(db,public_metadata=True)
        page=WatchPage(URL)
        page.feed('<iframe title="Morning song" src="https://www.youtube.com/embed/abcdefghijk"></iframe>'
                  f'<a href="{unrelated}">Another show</a>')
        self.assertTrue(expand_demand_links(self.connect,job,DiscoveryLanding(page,2),public_metadata=True))
        with self.connect() as db:
            terms=dict(db.execute('SELECT watch_url,hint_terms FROM mobster_video_watch_job'))
            self.assertIn('morning song',terms[child])
            self.assertNotIn('backstage',terms[child])
            self.assertNotIn('ocean',terms[unrelated])
            db.execute('DELETE FROM mobster_video_demand')
            ticket=self.service.consider(db,'ocean currents')[1]
        self.assertEqual(self.service.prioritize(*ticket),1)
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT watch_url FROM mobster_video_validation').fetchall(),[(child,)])
            self.assertEqual(self.search(kind='refresh')['results'],[])

    def test_child_only_metadata_slot_survives_short_poll_window_for_active_demand(self):
        from backend.mobster.video_frontier import enqueue_metadata_only, validation_delay
        host = 'https://www.youtube.com'
        older, child = [host+'/watch?v='+c*11 for c in 'az']
        self.service.public_index = True
        with self.connect() as db:
            enqueue_metadata_only(db,[older],1)
            db.execute("UPDATE mobster_video_watch_job SET due=now()-interval '3 minutes'")
            key = self.service.consider(db,'ocean currents',[])[1][0]
            enqueue_metadata_only(db,[child],1,key)
            db.execute("UPDATE mobster_video_validation SET deadline=now()-interval '3 seconds'")
            db.execute("""UPDATE mobster_video_crawl_source SET watch_after=now()+interval '18 seconds'
                          WHERE origin=%s""",(host,))
            self.assertIsNone(claim(db,public_metadata=True))
            self.assertEqual(validation_delay(db,60),60)
            self.assertEqual(validation_delay(db,60,public_metadata=True),18)
        with patch.object(self.service,'dispatch') as dispatch:
            response = self.search(kind='refresh')
            self.assertEqual(response['results'],[])
            self.assertEqual(response['recheck_after_seconds'],25)
            self.assertIsNone(self.search('city lights',kind='refresh')['recheck_after_seconds'])
            dispatch.assert_not_called()
        with self.connect() as db:
            self.assertEqual(db.execute("""SELECT j.priority, v.deadline<now()
                FROM mobster_video_validation v JOIN mobster_video_watch_job j USING(watch_url)
                WHERE v.fingerprint=%s""",(key,)).fetchall(),[(1,True)])
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()")
            self.assertEqual(self.service.progress(db,'ocean currents')[1],10)
            self.assertEqual(validation_delay(db,60,public_metadata=True),1)
            self.assertEqual(claim(db,public_metadata=True)[0],child)
            self.assertIsNone(claim(db,public_metadata=True))

    def test_child_recheck_ignores_html_failures_and_slots_outside_demand(self):
        from backend.mobster.video_frontier import enqueue_metadata_only, validation_delay
        child = 'https://www.youtube.com/watch?v=abcdefghijk'
        self.service.public_index = True
        with self.connect() as db:
            key = self.service.consider(db,'ocean currents',[])[1][0]
            enqueue(db,[URL],1,key)
            enqueue_metadata_only(db,[child],1,key)
            db.execute("UPDATE mobster_video_validation SET deadline=now()-interval '3 seconds'")
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()+interval '18 seconds'")
            db.execute("UPDATE mobster_video_watch_job SET outcome='retry' WHERE watch_url=ANY(%s)",([child,URL],))
            self.assertIsNone(self.service.progress(db,'ocean currents')[1])
            self.assertEqual(validation_delay(db,60,public_metadata=True),60)
            db.execute("UPDATE mobster_video_watch_job SET outcome=NULL")
            db.execute("UPDATE mobster_video_demand SET expires_at=now()+interval '5 seconds'")
            self.assertIsNone(self.service.progress(db,'ocean currents')[1])
            self.assertEqual(validation_delay(db,60,public_metadata=True),60)

    def test_untried_html_child_retains_turn_until_public_demand_expires(self):
        from backend.mobster.video_frontier import validation_delay
        self.service.public_index=True
        child=ORIGIN+'/watch/html-child'
        other='https://unrelated.example.org/watch/older'
        with self.connect() as db:
            register(db,'https://unrelated.example.org',watch=True)
            enqueue(db,[other],0)
            db.execute("UPDATE mobster_video_watch_job SET due=now()-interval '3 minutes'")
            key=self.service.consider(db,'ocean currents')[1][0]
            enqueue(db,[child],1,key)
            db.execute("UPDATE mobster_video_validation SET deadline=now()-interval '3 seconds'")
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()+interval '18 seconds' WHERE origin=%s",(ORIGIN,))
            self.assertEqual(validation_delay(db,60,public_metadata=True),18)
            self.assertEqual(self.service.progress(db,'ocean currents')[1],25)
            # No bypass of the publisher cooldown. Once due, the active
            # query-linked HTML child wins over unrelated old backfill.
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now() WHERE origin=%s",(ORIGIN,))
            self.assertEqual(claim(db,public_metadata=True)[0],child)

    def test_deferred_leader_keeps_its_turn_when_a_landing_page_finishes_later(self):
        from backend.mobster.video_frontier import enqueue_metadata_only
        host='https://www.youtube.com'
        first, child=[host+'/watch?v='+c*11 for c in 'za']
        with self.connect() as db:
            key=self.service.consider(db,'planet formation',[])[1][0]
            enqueue_metadata_only(db,[first],2,key)
            # A publisher slot opens just after the direct nomination's
            # validation window. A later page still has a live child link.
            db.execute("UPDATE mobster_video_validation SET deadline=now()-interval '6 seconds'")
            enqueue_metadata_only(db,[child],1,key)
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()+interval '5 seconds'")
            self.assertIsNone(claim(db,public_metadata=True))
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()")
            self.assertIsNone(claim(db))
            self.assertEqual(claim(db,public_metadata=True)[0],first)
            self.assertIsNone(claim(db,public_metadata=True))
            self.assertEqual(db.execute("""SELECT deadline<now() FROM mobster_video_validation
                WHERE watch_url=%s""",(first,)).fetchone(),(True,))
            self.assertEqual(db.execute("""SELECT priority,lease_id FROM mobster_video_watch_job
                WHERE watch_url=%s""",(child,)).fetchone(),(1,None))

    def test_deferred_leader_yields_to_newer_live_primary(self):
        from backend.mobster.video_frontier import enqueue_metadata_only
        host='https://www.youtube.com'
        old,fresh=[host+'/watch?v='+c*11 for c in 'az']
        with self.connect() as db:
            one=self.service.consider(db,'night sky',[])[1][0]
            enqueue_metadata_only(db,[old],2,one)
            db.execute("UPDATE mobster_video_validation SET deadline=now()-interval '8 seconds'")
            two=self.service.consider(db,'how volcanoes form',[])[1][0]
            enqueue_metadata_only(db,[fresh],2,two)
            self.assertEqual(claim(db,public_metadata=True)[0],fresh)

    def test_active_demand_precedes_old_metadata_and_respects_the_origin_wait(self):
        from backend.mobster.video_frontier import enqueue_metadata_only
        host='https://www.youtube.com'
        old, fresh=[host+'/watch?v='+c*11 for c in 'az']
        with self.connect() as db:
            enqueue_metadata_only(db,[old],2)
            db.execute("UPDATE mobster_video_watch_job SET due=now()-interval '3 minutes'")
            key,_,_=self.service.consider(db,'weather forecasting',[])[1]
            enqueue_metadata_only(db,[fresh],1,key)
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()+interval '45 seconds'")
            self.assertIsNone(claim(db,public_metadata=True))
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()")
            self.assertEqual(claim(db,public_metadata=True)[0],fresh)

    def test_live_search_takes_first_free_turn_ahead_of_hours_of_backfill(self):
        with self.connect() as db:
            db.execute("""INSERT INTO mobster_video_watch_job(watch_url,origin,due,priority)
                SELECT %s||'/watch/old-'||i,%s,now()-interval '6 hours',i %% 3
                FROM generate_series(1,172) i""",(ORIGIN,ORIGIN))
            key=self.service.consider(db,'ocean currents',[])[1][0]
            enqueue(db,[URL],2,key)
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()+interval '1 minute'")
            self.assertIsNone(claim(db))
        with self.connect() as db:
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()")
            job=claim(db)
            self.assertEqual(job[0],URL)
            self.assertIsNone(claim(db))
            self.assertTrue(finish(db,job,parse(page().split('<a ',1)[0]),0))
            self.assertIn('/watch/old-',claim(db)[0])
        with patch.object(self.service,'dispatch') as dispatch:
            self.assertEqual([r['url'] for r in self.search(kind='refresh')['results']],[URL])
            dispatch.assert_not_called()

    def test_old_queue_keeps_its_turn_when_demand_expires_or_is_not_due(self):
        older, another = ORIGIN+'/watch/older', ORIGIN+'/watch/another'
        with self.connect() as db:
            key=self.service.consider(db,'ocean currents',[])[1][0]
            enqueue(db,[older,another],0)
            enqueue(db,[URL],2,key)
            db.execute("UPDATE mobster_video_watch_job SET due=now()+interval '1 day' WHERE watch_url=%s",(URL,))
            job=claim(db)
            self.assertEqual(job[0],older)
            self.assertTrue(finish(db,job,None,0))
            db.execute("UPDATE mobster_video_watch_job SET due=now()-interval '75 minutes' WHERE watch_url=%s",(another,))
            db.execute("UPDATE mobster_video_watch_job SET due=now() WHERE watch_url=%s",(URL,))
            db.execute("UPDATE mobster_video_demand SET expires_at=now()-interval '1 second'")
            # Once demand expires the normal 60-minute priority bonus applies.
            with db.transaction(force_rollback=True):
                self.assertEqual(claim(db)[0],another)
            db.execute("UPDATE mobster_video_watch_job SET due=now()-interval '45 minutes' WHERE watch_url=%s",(another,))
            self.assertEqual(claim(db)[0],URL)

    def test_deferred_metadata_lead_precedes_aged_work_only_until_demand_expiry(self):
        from backend.mobster.video_frontier import enqueue_metadata_only
        host='https://www.youtube.com'
        old, fresh=[host+'/watch?v='+c*11 for c in 'az']
        with self.connect() as db:
            enqueue_metadata_only(db,[old],0)
            db.execute("UPDATE mobster_video_watch_job SET due=now()-interval '12 hours'")
            key=self.service.consider(db,'ocean currents',[])[1][0]
            enqueue_metadata_only(db,[fresh],2,key)
            db.execute("UPDATE mobster_video_validation SET deadline=now()-interval '2 seconds'")
            self.assertIsNone(claim(db))
            with db.transaction(force_rollback=True):
                db.execute("UPDATE mobster_video_demand SET expires_at=now()")
                self.assertEqual(claim(db,public_metadata=True)[0],old)
            self.assertEqual(claim(db,public_metadata=True)[0],fresh)

    def test_active_child_cannot_displace_live_direct_result_by_age(self):
        child=ORIGIN+'/watch/child'
        with self.connect() as db:
            key=self.service.consider(db,'ocean currents',[])[1][0]
            enqueue(db,[child],1,key)
            db.execute("UPDATE mobster_video_watch_job SET due=now()-interval '8 hours'")
            enqueue(db,[URL],2,key)
            self.assertEqual(claim(db)[0],URL)

    def test_worker_wakes_at_latest_lease_or_cooldown_only_for_live_demand(self):
        from backend.mobster.video_frontier import validation_delay
        with self.connect() as db:
            key,_,_=self.service.consider(db,'ocean currents',[])[1]
            enqueue(db,[URL],2,key)
            db.execute("UPDATE mobster_video_watch_job SET due=now()+interval '2 seconds'")
            db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()+interval '4 seconds'")
            self.assertEqual(validation_delay(db,60),4)
            self.assertEqual(validation_delay(db,3),3)
            self.assertIsNone(claim(db))
            db.execute("UPDATE mobster_video_demand SET expires_at=now()-interval '1 second'")
            self.assertEqual(validation_delay(db,60),60)

    def test_revisit_adapts_to_changes_and_distinct_demand_without_bypassing_host(self):
        with self.connect() as db:
            def revisit(record, hours):
                db.execute("UPDATE mobster_video_crawl_source SET watch_after=now()")
                db.execute("UPDATE mobster_video_watch_job SET due=now() WHERE watch_url=%s",(URL,))
                self.assertTrue(finish(db,claim(db),record,90))
                self.assertEqual(db.execute("""SELECT due=now()+%s*interval '1 hour',
                    watch_after=now()+interval '90 seconds' FROM mobster_video_watch_job
                    JOIN mobster_video_crawl_source USING(origin) WHERE watch_url=%s""",
                    (hours,URL)).fetchone(),(True,True))
            record=parse(page())
            enqueue(db,[URL],2)
            revisit(record,24)
            db.execute("UPDATE mobster_video_watch_job SET due=now() WHERE watch_url=%s",(URL,))
            for query in ('ocean currents','currents of the ocean'):
                key,_,_=self.service.consider(db,query,[])[1]
                enqueue(db,[URL],2,key)
            revisit(record,12)
            changed=parse(page(name='Changing ocean currents'))
            revisit(changed,6)
            revisit(changed,24)
            revisit(None,168)
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_public_video_search_document").fetchone()[0],0)

    def test_topic_rank_precedes_opaque_url_order_in_a_single_nomination_batch(self):
        from backend.mobster.video_frontier import enqueue_metadata_only
        from backend.mobster.video_demand import discovery_candidates
        first='https://www.youtube.com/watch?v=zzzzzzzzzzz'
        second='https://www.youtube.com/watch?v=aaaaaaaaaaa'
        hits=[row('Marine life documentary',second,provider='web'),
              row('Ocean currents',first,provider='web')]
        ordered=discovery_candidates('ocean currents',hits,expand=True)
        self.assertEqual([h['url'] for h in ordered],[first,second])
        with self.connect() as db:
            self.assertEqual(enqueue_metadata_only(db,[h['url'] for h in ordered],2),2)
            job=claim(db,public_metadata=True)
            self.assertEqual(job[0],first)
            self.assertIsNone(claim(db,public_metadata=True))

    def test_publisher_diagnostics_never_log_arbitrary_error_text(self):
        from backend.mobster.video_frontier import publisher_failure
        self.assertEqual(publisher_failure(ValueError('publisher response too large')),'body_limit')
        self.assertEqual(publisher_failure(ValueError('unsupported HTTP encoding')),'encoding')
        self.assertEqual(publisher_failure(ValueError('private https://example.org/?token=1')),'invalid')

    def test_tied_watch_leads_reach_the_eight_new_origin_budget(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        from backend.mobster.video_demand import discovery_candidates
        query = 'ocean currents'
        pages = [{'url':f'https://p{i}.example.org/programs/1', 'title':query} for i in range(8)]
        videos = [{'url':f'https://v{i}.example.org/watch/1', 'title':query} for i in range(4)]
        hits = _web_shortlist(pages + videos, query)
        self.assertEqual(hits[-1]['url'], videos[-1]['url'])
        self.assertEqual(discovery_candidates(query, hits), rank(query, hits))
        self.service.public_index = True
        self.service.sources = (Provider('web', lambda _:hits, 10, web_hints=True),)
        with self.connect() as db:
            ticket = self.service.consider(db, query, [])[1]
        self.assertEqual(self.service.discover(*ticket), 'partial')
        with self.connect() as db:
            jobs = {r[0] for r in db.execute('SELECT watch_url FROM mobster_video_watch_job')}
            self.assertEqual(jobs, {r['url'] for r in videos + pages[:4]})
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document')
                             .fetchone(), (0,))
        self.assertEqual(hits[-1]['url'], videos[-1]['url'])

    def test_opaque_stronger_title_still_wins_over_watch_paths(self):
        from backend.mobster.video_discovery_providers import _hints
        from backend.mobster.video_demand import discovery_candidates
        items = [{'url':ORIGIN+'/programs/topic', 'title':'Ocean currents'},
                 {'url':'https://films.example.org/watch/1', 'title':'Ocean currents explained'}]
        hits = list(_hints(items, 'url', public_web_pages=True))
        result = discovery_candidates('ocean currents', hits, expand=True)
        self.assertEqual([r['url'] for r in result], [r['url'] for r in items])
        self.assertGreater(result[0]['relevance_tier'], result[1]['relevance_tier'])

    def test_mixed_web_batch_preserves_ranking_across_transports(self):
        metadata='https://www.youtube.com/watch?v=zzzzzzzzzzz'
        weak=[row('Marine biology',f'https://news{i}.example.org/watch/8',provider='web')
              for i in range(4)]
        hits=[*weak,row('Ocean currents',metadata,provider='web')]
        self.service.public_index=True
        self.service.sources=(Provider('general-web',lambda _:hits,10,web_hints=True),)
        with self.connect() as db:
            ticket=self.service.consider(db,'ocean currents',[])[1]
        self.assertEqual(self.service.discover(*ticket),'partial')
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_watch_job').fetchone(),(5,))
            self.assertEqual(claim(db,public_metadata=True)[0],metadata)
            self.assertIn(claim(db)[0],{hit['url'] for hit in weak})
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document').fetchone(),(0,))

    def test_stronger_html_lead_precedes_metadata_without_promoting_deferred_html(self):
        metadata='https://www.youtube.com/watch?v=zzzzzzzzzzz'
        deferred=ORIGIN+'/watch/2'
        hits=[row('Marine biology',metadata,provider='web'),
              row('Ocean currents',URL,provider='web'),
              row('Ocean currents course',deferred,provider='web')]
        self.service.public_index=True
        self.service.sources=(Provider('general-web',lambda _:hits,10,web_hints=True),)
        with self.connect() as db:
            ticket=self.service.consider(db,'ocean currents',[])[1]
            enqueue(db,[deferred],0)
            db.execute("UPDATE mobster_video_watch_job SET due=now()+interval '1 hour',outcome='retry'")
        self.assertEqual(self.service.discover(*ticket),'partial')
        with self.connect() as db:
            self.assertEqual(claim(db,public_metadata=True)[0],URL)
            self.assertEqual(claim(db,public_metadata=True)[0],metadata)
            self.assertEqual(db.execute("""SELECT priority,due>now(),outcome FROM mobster_video_watch_job
                WHERE watch_url=%s""",(deferred,)).fetchone(),(0,True,'retry'))

    def test_metadata_jobs_survive_shared_budget_and_demand_expiry_without_html(self):
        from hashlib import sha256
        from backend.mobster.video_frontier import enqueue_metadata_only
        from backend.mobster.video_crawl_runner import claim as claim_sitemap
        from backend.mobster.video_provider_admission import MetadataWithdrawn
        origin='https://www.youtube.com'
        urls=[origin+'/watch?v=abcdefghijk',origin+'/watch?v=12345678901']
        endpoint=origin+'/oembed'
        registry=[{'endpoints':[{'schemes':[origin+'/watch*'],'url':endpoint}]}]
        budget='oembed:'+sha256(b'www.youtube.com').hexdigest()
        def record(url, api, **kwargs):
            self.assertEqual((api,kwargs),(endpoint,{'withdrawal_errors':True}))
            return (identity(url),url,endpoint,'www.youtube.com','Ocean currents',
                    origin+'/cover.jpg',180,None,None,None,None)
        self.service.public_index=True
        self.service.sources=(Provider('general-web',lambda _:[
            row('Ocean currents',u,provider='untrusted') for u in urls],10,web_hints=True),)
        with self.connect() as db:
            key,generation,phrase=self.service.consider(db,'ocean currents',[])[1]
            db.execute("UPDATE mobster_video_crawl_source SET enabled=false WHERE origin=%s",(ORIGIN,))
            db.execute("""INSERT INTO mobster_video_provider_budget(provider,next_at)
                VALUES (%s,now()+interval '90 seconds')""",(budget,))
        self.assertEqual(self.service.discover(key,generation,phrase),'partial')
        with patch('backend.mobster.video_provider_admission.publisher_video_registry',return_value=registry), \
             patch('backend.mobster.video_provider_admission.verify_video_response',side_effect=record) as verify, \
             patch('backend.mobster.video_watch.fetch',side_effect=AssertionError('HTML request')) as html:
            with self.connect() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_watch_job').fetchone(),(2,))
                self.assertIsNone(claim(db))  # strict worker cannot acquire metadata-only origin
                self.assertIsNone(claim_sitemap(db))  # never crawl its sitemap
            self.assertTrue(run_one(self.connect,public_metadata=True))
            verify.assert_not_called()
            with self.connect() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_validation').fetchone(),(2,))
                self.assertEqual(db.execute("""SELECT count(*) FROM mobster_video_watch_job
                    WHERE due>now() AND failures=0 AND lease_id IS NULL""").fetchone(),(1,))
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document').fetchone(),(0,))
                # Coalesce a later live demand onto the deferred job without
                # advancing its due timestamp or sharing user query text.
                second_key,_,_=self.service.consider(db,'ocean currents lecture',[])[1]
                self.assertEqual(enqueue_metadata_only(db,urls,2,second_key),2)
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_validation').fetchone(),(4,))
                self.assertEqual(db.execute("""SELECT count(*) FROM mobster_video_watch_job
                    WHERE due>now() AND failures=0""").fetchone(),(1,))
                db.execute('DELETE FROM mobster_video_demand')
                # Simulate clock passage in the disposable database ONLY.
                # The new process has no query ticket or in-memory provider list.
                db.execute("UPDATE mobster_video_provider_budget SET next_at=now()-interval '1 second' WHERE provider=%s",(budget,))
                db.execute("UPDATE mobster_video_watch_job SET due=now()")
                db.execute("UPDATE mobster_video_crawl_source SET watch_after=now() WHERE origin=%s",(origin,))
            restarted=Discovery(self.connect,b'y'*32,[],public_index=True)
            self.addCleanup(restarted.close)
            self.assertTrue(run_one(restarted.connect,public_metadata=True))
            self.assertEqual(verify.call_count,1)
            self.assertFalse(run_one(restarted.connect,public_metadata=True))
            with self.connect() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_public_video_search_document').fetchone(),(1,))
                self.assertEqual(db.execute("""SELECT count(*) FROM mobster_video_watch_job
                    WHERE outcome IS NULL""").fetchone(),(1,))
                db.execute("UPDATE mobster_video_provider_budget SET next_at=now()-interval '1 second' WHERE provider=%s",(budget,))
                db.execute("UPDATE mobster_video_crawl_source SET watch_after=now() WHERE origin=%s",(origin,))
            self.assertTrue(run_one(restarted.connect,public_metadata=True))
            self.assertEqual(verify.call_count,2)
            with self.connect() as db:
                self.assertEqual(db.execute('SELECT count(*) FROM mobster_public_video_search_document').fetchone(),(2,))
                self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_watch_job WHERE outcome='review'").fetchone(),(2,))
                self.assertTrue(db.execute("SELECT next_at>now()+interval '80 seconds' FROM mobster_video_provider_budget WHERE provider=%s",(budget,)).fetchone()[0])
                # Revisit can withdraw an explicitly denied existing video.
                db.execute("UPDATE mobster_video_provider_budget SET next_at=now()-interval '1 second' WHERE provider=%s",(budget,))
                db.execute("UPDATE mobster_video_crawl_source SET watch_after=now() WHERE origin=%s",(origin,))
                db.execute("UPDATE mobster_video_watch_job SET due=now() WHERE watch_url=%s",(urls[0],))
            verify.side_effect=MetadataWithdrawn('publisher denied retention')
            self.assertTrue(run_one(restarted.connect,public_metadata=True))
            with self.connect() as db:
                self.assertEqual(db.execute('SELECT watch_url FROM mobster_public_video_search_document').fetchall(),[(urls[1],)])
                db.execute("UPDATE mobster_video_crawl_source SET enabled=false,watch_allowed=false WHERE origin=%s",(origin,))
                self.assertEqual(enqueue_metadata_only(db,urls,2),0)
            self.assertFalse(run_one(restarted.connect,public_metadata=True))
            html.assert_not_called()
        with self.assertRaises(ValueError):
            observe(urls[0],origin,fetcher=lambda *_a,**_k:self.fail('metadata-only HTML fetch'))

    def test_permanent_public_move_keeps_demand_in_original_frontier(self):
        from backend.mobster.video_sitemap_crawler import PublisherHTTPError
        child='https://fresh-publisher.example.org/programmes/one'
        with self.connect() as db:
            key,_,_=self.service.consider(db,'ocean currents',[])[1]
            enqueue(db,[URL],2,key)
        calls=[]
        def inspect(url,origin,*,public_metadata=False):
            def get(u,*a,**kw):
                calls.append(u)
                if u.endswith('/robots.txt'):
                    return b'User-agent: *'
                if url == URL:
                    raise PublisherHTTPError(308,child)
                return page().replace(URL,child).replace(ORIGIN,'https://fresh-publisher.example.org').encode()
            return observe(url,origin,fetcher=get,sleep=lambda _:None,public_metadata=public_metadata)
        self.assertTrue(run_one(self.connect,inspect,public_metadata=True))
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT watch_url FROM mobster_video_validation').fetchall(),[(child,)])
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_public_video_search_document').fetchone(),(0,))
            self.assertEqual(db.execute('SELECT outcome FROM mobster_video_watch_job WHERE watch_url=%s',(URL,)).fetchone(),('withdrawn',))
        self.assertEqual(calls,[ORIGIN+'/robots.txt',URL])
        self.assertTrue(run_one(self.connect,inspect,public_metadata=True))
        self.assertEqual(calls[-2:],['https://fresh-publisher.example.org/robots.txt',child])
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT watch_url FROM mobster_public_video_search_document').fetchall(),[(child,)])

    def test_sitemap_opaque_hint_survives_checkpoint_and_waits_for_page_evidence(self):
        from backend.mobster import video_crawl_runner as crawler
        from backend.mobster.video_sitemap_crawler import harvest
        from backend.tests.test_video_sitemap_crawler import VIDEO
        url=ORIGIN+'/programme/173'
        xml=VIDEO.replace(b'https://example.org',ORIGIN.encode()).replace(b'/watch/one',b'/programme/173')
        def read(u,*args):
            if u.endswith('robots.txt'):
                return b'User-agent: *\nDisallow: /private/\n'
            return xml
        def harvest_local(*args,**kw):
            return harvest(*args,fetcher=read,sleeper=lambda _:None,**kw)
        report=crawler.run_round(self.connect,max_sources=1,harvester=harvest_local)
        self.assertEqual(report[0]['declared_hints_observed'],1)
        with self.connect() as db:
            self.assertEqual(db.execute("SELECT watch_url,hint_terms FROM mobster_video_watch_job").fetchall(),
                             [(url,'moon')])
            self.assertEqual(db.execute("SELECT count(*) FROM mobster_video_search_document").fetchone()[0],0)
            db.execute("UPDATE mobster_video_crawl_source SET next_due_at=now(),watch_after=now()")
            key,_,_=self.service.consider(db,'moon',[])[1]
            enqueue(db,[url],2,key,metadata_evidence=True)
            self.assertIsNone(crawler.claim(db))
            self.assertEqual(claim(db)[0],url)

    def test_public_wat_hints_respect_metadata_only_and_no_html(self):
        from backend.mobster.video_open_web import discover_once
        from backend.mobster.video_crawl_runner import claim as claim_map
        url='https://www.youtube.com/watch?v=abcdefghijk'
        with patch('backend.mobster.video_open_web.snapshot_candidates',return_value=(url,)):
            self.assertEqual(discover_once(self.connect,public_metadata=True),1)
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document').fetchone()[0],0)
            self.assertIsNone(claim(db))
            self.assertEqual(claim_map(db)[0],ORIGIN)
            self.assertIsNone(claim_map(db))
            self.assertEqual(claim(db,public_metadata=True)[0],url)

    def test_parallel_maintenance_claims_distinct_origins(self):
        from backend.mobster.video_crawl_runner import nominate_open_web
        origins = ['https://p'+str(i)+'.example.org' for i in range(3)]
        urls = [origin+'/watch/one' for origin in origins]
        with self.connect() as db:
            nominate_open_web(db, urls)
            enqueue(db,urls,2)
        barrier = threading.Barrier(3)
        seen = []
        lock = threading.Lock()
        def observer(url, origin):
            with lock:
                seen.append(origin)
            barrier.wait(timeout=5)
            return None,2
        with patch.object(self.service,'scan'), \
            patch('backend.mobster.video_demand.run_one',side_effect=lambda conn:run_one(conn,observer)):
            self.service.start()
            deadline = time.monotonic()+10
            while time.monotonic()<deadline:
                with self.connect() as db:
                    if db.execute("SELECT count(*) FROM mobster_video_watch_job WHERE outcome='withdrawn'").fetchone()[0]==3:
                        break
                time.sleep(.05)
            self.service.close()
        self.assertEqual(set(seen),set(origins))
        self.assertEqual(len(seen),3)

    def test_same_origin_links_are_topic_searchable_only_after_verification(self):
        from backend.mobster.video_watch import Observation
        related = ORIGIN+'/watch/related'
        extra = ('<a href="/watch/other">Unrelated film</a>'
                 '<a href="/watch/related?utm_source=page">Jazz guitar lesson</a>'
                 '<a rel="nofollow" href="/watch/hidden">Jazz guitar lesson</a>')
        self.service.public_index=True
        with self.connect() as db:
            enqueue(db,[URL],2)
            self.assertTrue(finish(db,claim(db),parse(page()+extra),0))
        with self.connect() as db:
            ticket=self.service.consider(db,'जैज़ गिटार सीखें',[])[1]
            self.assertIsNone(db.execute("SELECT 1 FROM mobster_video_watch_job WHERE watch_url=%s",
                                         (ORIGIN+'/watch/hidden',)).fetchone())
        self.assertEqual(self.service.prioritize(*ticket),1)
        with patch.object(self.service,'dispatch') as dispatch:
            self.assertEqual(self.search('जैज़ गिटार सीखें',kind='refresh')['results'],[])
            with self.connect() as db:
                job=claim(db)
                self.assertEqual(job[0],related)
                self.assertTrue(finish(db,job,Observation('Jazz guitar lesson',ORIGIN+'/cover.jpg',
                                                           180,None,(),None),0))
            results=self.search('जैज़ गिटार सीखें',kind='refresh')['results']
            self.assertEqual([hit['url'] for hit in results],[related])
            self.assertNotIn('hint_terms',results[0])
            dispatch.assert_not_called()

    def test_late_captions_can_name_existing_thumbnail_links_after_the_cap(self):
        # The first eight thumbnails have no labels. Later text links
        # point back to them, sometimes with only a title attribute.
        html = page()+''.join(f'<a href="/watch/item{i}"></a>' for i in range(1,8))
        html += ('<a href="/watch/item1?utm_source=caption">Ocean waves</a>'
                 '<a href="/watch/item2" title="Jazz guitar lesson"></a>'
                 '<a href="/watch/item3" rel="nofollow">Jazz guitar lesson</a>'
                 '<a href="/watch/item9">Jazz guitar lesson</a>'
                 '<a href="https://other.example.org/watch/2" title="City lights"></a>')
        observation = parse(html)
        self.assertEqual(len(observation.links),8)
        self.assertNotIn(ORIGIN+'/watch/item9',observation.links)
        labels = dict(observation.link_titles)
        self.assertEqual(labels[ORIGIN+'/watch/item1'].strip(),'Ocean waves')
        self.assertEqual(labels[ORIGIN+'/watch/item3'],'')
        self.assertEqual(dict(observation.external_links)['https://other.example.org/watch/2'],'City lights')
        self.service.public_index = True
        with self.connect() as db:
            enqueue(db,[URL],2)
            self.assertTrue(finish(db,claim(db),observation,0))
        with self.connect() as db:
            ticket = self.service.consider(db,'jazz guitar lesson',[])[1]
        self.assertEqual(self.service.prioritize(*ticket),1)
        with self.connect() as db:
            self.assertEqual(claim(db)[0],ORIGIN+'/watch/item2')
            self.assertEqual(db.execute('SELECT watch_url FROM mobster_public_video_search_document').fetchall(),
                             [(URL,)])

    def test_background_anchor_does_not_rename_an_active_demand_hint(self):
        with self.connect() as db:
            enqueue(db,[URL],2,hint_titles={URL:'Ocean currents'})
            enqueue(db,[URL],0,hint_titles={URL:'Next item'})
            self.assertEqual(db.execute('SELECT priority,hint_terms FROM mobster_video_watch_job').fetchone(),
                             (2,'ocean currents'))

    def test_cross_origin_discovery_after_verified_watch(self):
        new = 'https://new.example.org/watch/lecture'
        disabled = 'https://disabled.example.org/watch/lesson'
        with self.connect() as db:
            db.execute("INSERT INTO mobster_video_crawl_source(origin,enabled,watch_allowed) VALUES (%s,false,false)",
                       ('https://disabled.example.org',))
            enqueue(db,[URL],2)
        observation = parse(page() + f'<a href="{new}">Ocean lesson</a><a href="{disabled}">Ocean lesson</a>')
        self.assertTrue(run_one(self.connect,lambda *_:(observation,2)))
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT hint_terms FROM mobster_video_watch_job WHERE watch_url=%s',(new,)).fetchone(),
                             ('ocean lesson',))
            self.assertIsNone(db.execute('SELECT 1 FROM mobster_video_watch_job WHERE watch_url=%s',(disabled,)).fetchone())
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_search_document WHERE watch_url=%s',(new,)).fetchone(),(0,))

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


    def test_public_demand_skips_visible_metadata_and_reports_local_progress(self):
        from backend.mobster.crawled_video_snapshot import import_snapshot
        from datetime import datetime, timezone
        self.service.public_index=True
        self.service.sources=()
        stamp=datetime.now(timezone.utc)
        with self.connect() as db:
            import_snapshot(db,[(identity(URL),URL,URL,'media.example.org','Ocean currents',
                                ORIGIN+'/picture.jpg',180,None,None,None,stamp)])
            ticket=self.service.consider(db,'ocean currents',[])[1]
        self.assertEqual(self.service.discover(*ticket),'unavailable')
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_watch_job').fetchone(),(0,))
            db.execute("UPDATE mobster_video_search_document SET admission_kind='legacy'")
            db.execute("UPDATE mobster_video_demand SET expires_at=now()-interval '1 second'")
            ticket=self.service.consider(db,'ocean currents',[])[1]
        self.assertEqual(self.service.discover(*ticket),'partial')
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT priority FROM mobster_video_watch_job').fetchone(),(2,))
            self.assertEqual(db.execute('SELECT state FROM mobster_video_demand').fetchone(),('partial',))


    def test_demand_does_not_reschedule_explicitly_blocked_metadata(self):
        from backend.mobster.crawled_video_snapshot import import_snapshot
        from datetime import datetime, timezone
        stamp=datetime.now(timezone.utc)
        self.service.public_index=True
        self.service.sources=()
        with self.connect() as db:
            import_snapshot(db,[(identity(URL),URL,URL,'media.example.org','Ocean currents',
                                ORIGIN+'/picture.jpg',180,None,None,None,stamp)])
            apply_reviews(db,[dict(canonical_key=identity(URL),observed_at=stamp.isoformat(),
                                   classification='blocked')],source='test')
            ticket=self.service.consider(db,'ocean currents',[])[1]
        self.assertEqual(self.service.discover(*ticket),'unavailable')
        with self.connect() as db:
            self.assertEqual(db.execute('SELECT count(*) FROM mobster_video_watch_job').fetchone(),(0,))
