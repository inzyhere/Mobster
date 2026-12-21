"""Fixture-only tests for bounded open-web snapshot discovery."""
from datetime import datetime, timezone
import gzip
import json
import unittest

from backend.mobster.video_snapshot_hints import CATALOGUE, DATA, choose_wat, extract_urls, snapshot_candidates


def record(page, links=(), kind='response'):
    return json.dumps({'Envelope': {'WARC-Header-Metadata': {
        'WARC-Type': kind, 'WARC-Target-URI': page}, 'Payload-Metadata': {
        'HTTP-Response-Metadata': {'HTML-Metadata': {'Links': list(links)}}}}}).encode() + b'\n'


class SnapshotHintTests(unittest.TestCase):
    def test_watch_links_and_iframes_share_one_public_identity(self):
        from backend.mobster.video_snapshot_hints import extract_hints
        from backend.mobster.video_discovery_urls import watch_target, plain_page
        page='https://press.example.org/news/feature'
        formats={
            'https://www.dailymotion.com/video/xabc123':[
                'https://geo.dailymotion.com/player/xabcd.html?video=xabc123',
                'https://www.dailymotion.com/embed/video/xabc123'],
            'https://vimeo.com/123':['https://player.vimeo.com/video/123'],
            'https://www.youtube.com/watch?v=abcdefghijk':[
                'https://www.youtube-nocookie.com/embed/abcdefghijk?start=4']}
        for expected,players in formats.items():
            for path in ('A@/href','IFRAME@/src'):
                with self.subTest(expected=expected,path=path):
                    links=[{'path':path,'url':u} for u in players]
                    self.assertEqual(extract_hints(gzip.compress(record(page,links))),[(expected,False)])
                    doc=json.loads(record(page,links))
                    html=doc['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
                    html['Head']={'Metas':[{'name':'robots','content':'nosnippet'}]}
                    self.assertEqual(extract_hints(gzip.compress(json.dumps(doc).encode()+b'\n')),[])
                    for u in players:
                        self.assertFalse(watch_target(u,metadata_evidence=True))
                        self.assertFalse(plain_page(u))
                    links.append({'path':'A@/href','url':expected})
                    self.assertEqual(extract_hints(gzip.compress(record(page,links))),[(expected,False)])

    def test_ambiguous_player_links_cannot_become_crawl_targets(self):
        from backend.mobster.video_snapshot_hints import extract_hints
        modern='https://geo.dailymotion.com/player/xabcd.html?video=xabc123'
        old='https://www.dailymotion.com/embed/video/'
        invalid=[modern+'&video=xother1',modern+'&playlist=xother1',modern+'#private',
                 modern.replace('/xabcd.html','.html'),modern+'&token=t',
                 modern.replace('?video=x','?video=k'),old+'ksecret',old+'xabc123?token=t',
                 old+'xabc123?utm_medium=link',old+'xabc123/extra',
                 'https://player.vimeo.com/video/123?h=private',
                 'https://www.youtube-nocookie.com/embed/videoseries?list=list']
        for path in ('A@/href','IFRAME@/src'):
            links=[{'path':path,'url':u} for u in invalid]
            self.assertEqual(extract_hints(gzip.compress(record('https://press.example.org/news/one',links))),[])

    def test_snapshot_public_titles_and_anchor_text_are_discovery_only(self):
        from backend.mobster.video_snapshot_hints import extract_hints
        watch = 'https://publisher.example.org/watch/one'
        other = 'https://new.example.org/watch/two'
        doc = json.loads(record(watch,[{'path':'A@/href','url':other,'text':'Mountain rescue'}]))
        html = doc['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
        html['Head'] = {'Title':'Ocean currents'}
        titles = {}
        hints = extract_hints(gzip.compress(json.dumps(doc).encode()+b'\n'),titles=titles)
        self.assertEqual(hints,[(watch,False),(other,False)])
        self.assertEqual(titles,{watch:'Ocean currents',other:'Mountain rescue'})

    def test_tracking_only_page_keeps_structured_hint_without_query_or_fragment(self):
        from backend.mobster.video_snapshot_hints import extract_hints
        page='https://publisher.example.org/programmes/coast'
        def sample(suffix,extra=()):
            doc=json.loads(record(page+suffix))
            html=doc['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
            html['Head']={'Metas':[
                {'property':'og:type','content':'video.other'},
                {'property':'og:video','content':'https://player.example.org/video/one'},
                {'property':'og:image','content':'https://images.example.org/one.jpg'},*extra]}
            return extract_hints(gzip.compress(json.dumps(doc).encode()+b'\n'))
        self.assertEqual(sample('?utm_source=weekly&gclid=one'),[(page,True)])
        for suffix in ('?token=private','?utm_source=first&utm_source=second',
                       '?utm_source=first#section','?utm_source=weekly&id=42'):
            self.assertEqual(sample(suffix),[])
        self.assertEqual(sample('?utm_source=feed',[{'name':'robots','content':'noindex'}]),[])

    def test_unique_head_player_is_a_weak_identity_even_on_a_non_video_page(self):
        from backend.mobster.video_snapshot_hints import extract_hints
        page='https://press.example.org/news/feature'
        player='https://player.vimeo.com/video/721'
        def read(*declarations):
            doc=json.loads(record(page))
            html=doc['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
            html['Head']={'Title':'Parent article','Metas':[
                {'property':'og:type','content':'article'},*declarations]}
            labels={}
            hits=extract_hints(gzip.compress(json.dumps(doc).encode()+b'\n'),titles=labels)
            self.assertNotIn('Parent article',labels.values())
            return hits
        og={'property':'og:video:secure_url','content':player}
        card={'name':'twitter:player','content':player+'?controls=0'}
        watch=[('https://vimeo.com/721',False)]
        self.assertEqual(read(og),watch)
        self.assertEqual(read(card,og),watch)
        self.assertEqual(read({'name':'twitter:player','content':
            'https://www.youtube-nocookie.com/embed/abcdefghijk'}),[
            ('https://www.youtube.com/watch?v=abcdefghijk',False)])
        for value in (player+'9',player+'?h=private','https://cdn.example.org/movie.mp4','https://['):
            self.assertEqual(read(og,{'property':'og:video','content':value}),[])
        for directive in ('noindex','nofollow','none','nosnippet','noarchive','noimageindex'):
            self.assertEqual(read(card,{'name':'robots','content':directive}),[])
        self.assertEqual(read(*([og]*255),{'name':'robots','content':'none'}),[])

    def test_resources_do_not_displace_watch_links_and_late_opt_out_is_respected(self):
        from backend.mobster.video_snapshot_hints import extract_hints
        page='https://press.example.org/news/feature'
        link={'path':'A@/href','url':'https://new.example.org/watch/one'}
        noise={'path':'IMG@/src','url':'https://cdn.example.org/logo.png'}
        def read(links,metas=None):
            doc=json.loads(record(page,links))
            html=doc['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
            html['Head']={'Metas':metas or []}
            return extract_hints(gzip.compress(json.dumps(doc).encode()+b'\n'))
        self.assertEqual(read([noise]*110+[link]),[(link['url'],False)])
        self.assertEqual(read([noise]*512+[link]),[])
        self.assertEqual(read([link],[{}]*256+[{'name':'robots','content':'nofollow'}]),[])

    def test_archived_embeds_become_weak_watch_hints_only(self):
        from backend.mobster.video_snapshot_hints import extract_hints, html_candidate
        yt='https://www.youtube-nocookie.com/embed/abcdefghijk?start=12'
        vimeo='https://player.vimeo.com/video/123456'
        links=[{'path':'IFRAME@/src','url':u} for u in [
            yt,yt,vimeo,vimeo+'?h=private',vimeo+'7?h=private',yt+'&token=private',
            'https://other.example.org/watch/not-a-player',
            'https://www.youtube.com/embed/videoseries?list=playlist']]
        links.append({'path':'IFRAME@/src','url':vimeo+'8','rel':'nofollow'})
        doc=json.loads(record('https://other.example.org/news/one',links))
        def read():
            return extract_hints(gzip.compress(json.dumps(doc).encode()+b'\n'))
        youtube='https://www.youtube.com/watch?v=abcdefghijk'
        expected=[(youtube,False),('https://vimeo.com/123456',False)]
        self.assertEqual(read(),expected)
        self.assertFalse(html_candidate(youtube))
        self.assertTrue(html_candidate(expected[1][0]))
        html=doc['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
        html['Head']={'Metas':[{'name':'robots','content':'nofollow'}]}
        self.assertEqual(read(),[])

    def test_link_title_upgrades_an_embed_slug_but_never_uses_opted_out_text(self):
        from backend.mobster.video_snapshot_hints import extract_hints
        watch = 'https://www.youtube.com/watch?v=abcdefghijk'
        embed = {'path':'IFRAME@/src', 'url':'https://www.youtube.com/embed/abcdefghijk'}
        link = {'path':'A@/href', 'url':watch, 'text':'Tides and coastal erosion'}
        page = 'https://publisher.example.org/articles/one'
        for links in ([embed, link], [link, embed]):
            raw = gzip.compress(record(page, links))
            titles = {}
            self.assertEqual(extract_hints(raw, titles=titles), [(watch,False)])
            self.assertEqual(titles, {watch:link['text']})
        doc = json.loads(record(page, [link]))
        html = doc['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
        html['Head'] = {'Metas':[{'name':'robots', 'content':'nosnippet'}]}
        titles = {}
        extract_hints(gzip.compress(json.dumps(doc).encode()+b'\n'), titles=titles)
        self.assertNotIn(link['text'], titles.values())

    def test_duplicate_samples_prefer_publisher_title_over_anchor_or_empty_page(self):
        from unittest.mock import patch
        watch = 'https://publisher.example.org/watch/one'
        anchor = record('https://other.example.org/', [{'path':'A@/href','url':watch,'text':'Click here'}])
        doc = json.loads(record(watch))
        html = doc['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
        html['Head'] = {'Title':'Ocean currents'}
        titled = json.dumps(doc).encode()+b'\n'
        for rows in ((titled,anchor,record(watch)), (record(watch),titled,anchor)):
            with self.subTest(order=rows.index(titled)), \
                    patch('backend.mobster.video_snapshot_hints.choose_wat_paths',return_value=('0','1','2')):
                titles = {}
                urls = snapshot_candidates(samples=3, titles=titles,
                    reader=lambda url,limit: gzip.compress(rows[int(url[-1])]))
                self.assertEqual(urls,(watch,))
                self.assertEqual(titles,{watch:'Ocean currents'})

    def test_title_map_respects_the_final_candidate_limit(self):
        from backend.mobster.video_snapshot_hints import extract_hints
        watch = 'https://publisher.example.org/watch/one'
        later = 'https://other.example.org/watch/two'
        titles = {}
        self.assertEqual(extract_hints(gzip.compress(record(watch)+record(later)),
                                       limit=1, titles=titles), [(watch,False)])
        self.assertEqual(set(titles), {watch})

    def test_one_invalid_link_does_not_hide_a_later_watch_link(self):
        links=[{'path':'A@/href','url':'https://[broken'},
               {'path':'A@/href','url':'https://new.example.org/watch/next'}]
        raw=gzip.compress(record('https://publisher.example.org/',links))
        self.assertEqual(extract_urls(raw),('https://new.example.org/watch/next',))

    def test_latest_manifest_and_fixed_archive_host(self):
        path = 'crawl-data/CC-MAIN-2026-47/segments/1234.0/wat/CC-MAIN-test.wat.gz'
        calls = []
        def reader(url, limit):
            calls.append(url)
            if url == CATALOGUE:
                return json.dumps([{'id': 'CC-MAIN-2025-43'}, {'id': 'CC-MAIN-2026-47'},
                                   {'id': '../../other'}]).encode()
            return gzip.compress((path + '\nhttps://elsewhere.example/evil.wat.gz\n').encode())
        self.assertEqual(choose_wat(reader=reader, now=datetime(2026,12,16,tzinfo=timezone.utc)), path)
        self.assertEqual(calls, [CATALOGUE, DATA+'crawl-data/CC-MAIN-2026-47/wat.paths.gz'])

    def test_cross_domain_links_and_dedup(self):
        a = 'https://publisher.example.org/watch/one'
        b = 'https://another.example.org/watch/two'
        raw = gzip.compress(record(a, [
            {'path': 'A@/href', 'url': b},
            {'path': 'A@/href', 'url': b},
            {'path': 'A@/href', 'url': 'https://another.example.org/watch/hidden', 'rel': 'nofollow'},
            {'path': 'IMG@/src', 'url': 'https://another.example.org/watch/image'},
            {'path': 'A@/href', 'url': 'https://127.0.0.1/watch/private'}]))
        self.assertEqual(extract_urls(raw), (a, b))
        self.assertEqual(extract_urls(raw, limit=1), (a,))

    def test_snapshot_candidates_reuses_fixed_archive_seed_source(self):
        path = 'crawl-data/CC-MAIN-2026-47/segments/1234.0/wat/CC-MAIN-test.wat.gz'
        url = 'https://publisher.example.org/watch/one'
        calls = []
        def reader(source, limit):
            calls.append(source)
            if source == CATALOGUE:
                return json.dumps([{'id': 'CC-MAIN-2026-47'}]).encode()
            if source.endswith('/wat.paths.gz'):
                return gzip.compress((path + '\n').encode())
            return gzip.compress(record(url))
        self.assertEqual(snapshot_candidates(reader=reader), (url,))
        self.assertEqual(calls, [CATALOGUE, DATA+'crawl-data/CC-MAIN-2026-47/wat.paths.gz',
                                 DATA+path])

    def test_multiple_distinct_archives_and_partial_failure(self):
        paths = ['crawl-data/CC-MAIN-2026-47/segments/1234.0/wat/CC-MAIN-'+str(i)+'.wat.gz'
                 for i in range(3)]
        calls = []
        def reader(url, limit):
            calls.append(url)
            if url == CATALOGUE:
                return json.dumps([{'id': 'CC-MAIN-2026-47'}]).encode()
            if url.endswith('/wat.paths.gz'):
                return gzip.compress(('\n'.join(paths)+'\n').encode())
            n = paths.index(url.removeprefix(DATA))
            if n == 1:
                raise TimeoutError()
            return gzip.compress(record('https://host'+str(n)+'.example.org/watch/one'))
        urls = snapshot_candidates(reader=reader, samples=3)
        self.assertEqual(set(urls), {'https://host0.example.org/watch/one',
                                     'https://host2.example.org/watch/one'})
        self.assertEqual(len(calls), 5)
        self.assertEqual(set(calls[2:]), {DATA+p for p in paths})
        for invalid in (0,9,True):
            with self.assertRaises(ValueError):
                snapshot_candidates(reader=reader,samples=invalid)

    def test_host_fairness_and_candidate_budget(self):
        host = 'https://publisher.example.org/watch/'
        others = ['https://second.example.org/watch/one',
                  'https://third.example.org/watch/one']
        raw = gzip.compress(b''.join(record(host+str(n)) for n in range(20))
                            + b''.join(record(url) for url in others))
        self.assertEqual(extract_urls(raw, limit=3), (host+'0', *others))
        self.assertEqual(extract_urls(raw), (host+'0', *others, host+'1', host+'2', host+'3'))
        for limit in (0, 129, True):
            with self.assertRaises(ValueError):
                extract_urls(raw, limit=limit)

    def test_metadata_led_seed_without_watch_path(self):
        page = 'https://publisher.example.org/programs/ocean-current'
        envelope = json.loads(record(page))
        html = envelope['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
        metas = [
            {'property': 'og:type', 'content': 'video.other'},
            {'property': 'og:video', 'content': 'https://publisher.example.org/player/1'},
            {'property': 'og:image', 'content': 'https://publisher.example.org/cover.jpg'},
        ]
        def sample(tags):
            html['Head'] = {'Metas': tags}
            return gzip.compress(json.dumps(envelope).encode() + b'\n')
        self.assertEqual(extract_urls(sample(metas)), (page,))
        self.assertEqual(extract_urls(sample(metas[:1])), ())
        self.assertEqual(extract_urls(sample(metas + [{'name': 'robots', 'content': 'noindex'}])), ())
        self.assertEqual(extract_urls(sample(metas + [{'property': 'og:type', 'content': 'article'}])), ())
        self.assertEqual(extract_urls(sample([dict(metas[0], content='article'), *metas[1:]])), ())

    def test_archived_nonvideo_pages_are_not_self_seeds(self):
        page = 'https://publisher.example.org/videos/product-show/'
        link = 'https://another.example.org/watch/individual'
        envelope = json.loads(record(page, [{'path':'A@/href','url':link}]))
        html = envelope['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
        html['Head'] = {'Metas':[{'property':'og:type','content':'website'}]}
        raw = gzip.compress(json.dumps(envelope).encode()+b'\n')
        self.assertEqual(extract_urls(raw), (link,))
        html['Head']['Metas'].append({'name':'robots','content':'nofollow'})
        self.assertEqual(extract_urls(gzip.compress(json.dumps(envelope).encode()+b'\n')), ())

    def test_strong_video_evidence_replaces_full_weak_bucket(self):
        from backend.mobster.video_snapshot_hints import extract_hints
        host = 'https://publisher.example.org'
        page = host+'/programs/ocean'
        envelope = json.loads(record(page))
        html = envelope['Envelope']['Payload-Metadata']['HTTP-Response-Metadata']['HTML-Metadata']
        html['Head'] = {'Metas':[
            {'property':'og:type','content':'video.other'},
            {'property':'og:video','content':host+'/player/1'},
            {'property':'og:image','content':host+'/cover.jpg'}]}
        weak = b''.join(record(host+'/videos/category'+str(i)) for i in range(4))
        raw = gzip.compress(weak+json.dumps(envelope).encode()+b'\n')
        self.assertEqual(extract_hints(raw, limit=1), [(page,True)])
        self.assertEqual(len(extract_hints(raw)),4)

    def test_nonresponse_and_nonvideo_ignored(self):
        raw = gzip.compress(record('https://example.org/watch/one', kind='request') +
                            record('https://example.org/news/article'))
        self.assertEqual(extract_urls(raw), ())


    def test_shared_archive_failure_stops_remaining_wat_reads(self):
        from unittest.mock import patch
        from urllib.error import HTTPError, URLError
        from socket import gaierror
        for error in (HTTPError(DATA,429,"busy",{"Retry-After":"7200"},None),
                      URLError(gaierror(-3,"DNS unavailable"))):
            with self.subTest(error=type(error).__name__), \
                 patch("backend.mobster.video_snapshot_hints.choose_wat_paths",
                       return_value=("one.wat.gz","two.wat.gz")):
                calls=[]
                def reader(url,limit):
                    calls.append(url)
                    raise error
                with self.assertRaises(type(error)):
                    snapshot_candidates(reader=reader,samples=2)
                self.assertEqual(calls,[DATA+"one.wat.gz"])


if __name__ == '__main__':
    unittest.main()
