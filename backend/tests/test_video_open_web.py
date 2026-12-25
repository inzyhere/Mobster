"""Cross-component checks for publisher discovery and queue integration."""
import gzip
import unittest

from backend.mobster.video_snapshot_hints import extract_urls
from backend.tests.test_video_snapshot_hints import record


class OpenWebTests(unittest.TestCase):
    def test_campaign_parameters_never_reach_the_frontier(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        from backend.mobster.video_watch import WatchPage, target
        page = 'https://publisher.example.org/watch/one'
        similar = 'https://other.example.org/watch/two'
        urls = [page+'?utm_source=feed&utm_campaign=lesson',page+'?gclid=click',similar+'?fbclid=click']
        excluded = [similar+str(i)+q for i,q in enumerate((
            '?utm_source=feed&token=secret','?utm_source=one&utm_source=two',
            '?si=private','?utm_source=feed#fragment','?utm_secret=abc',
            '?utm_id=x&id=42','?utm_source=a;key=abc','?v=abc','?utm_source=x&h=private'))]
        items = [{'url':u,'title':'Ocean currents'} for u in urls+excluded]
        self.assertFalse(any(target(u) for u in urls+excluded))
        self.assertEqual([r['url'] for r in _web_shortlist(items,'ocean currents')],[page,similar])
        parser=WatchPage('https://publisher.example.org/watch/other')
        parser.feed(''.join('<a href="'+u+'">Ocean currents</a>' for u in urls+excluded))
        self.assertEqual(list(parser.links),[page])
        self.assertEqual(list(parser.external_links),[similar])
        links = [{'path':'A@/href','url':u} for u in urls+excluded]
        raw = gzip.compress(record(urls[0],links))
        self.assertCountEqual(extract_urls(raw),[page,similar])

    def test_campaign_normalization_cannot_open_media_or_opt_outs(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        from backend.mobster.video_watch import WatchPage
        origin='https://publisher.example.org'
        urls=[origin+'/watch/file.mp4',origin+'/watch/../private','http://publisher.example.org/watch/insecure',
              'https://127.0.0.1/watch/private','https://user@publisher.example.org/watch/one',
              'https://www.youtube.com/watch','https://youtu.be/invalid']
        self.assertEqual(_web_shortlist([{'url':u+'?utm_source=video','title':'Ocean'}
                                         for u in urls],'ocean'),[])
        parser=WatchPage(origin+'/watch/other')
        parser.feed('<a href="/watch/one?utm_source=link" rel="nofollow">Ocean</a>')
        self.assertFalse(parser.links)

    def test_deep_opaque_publisher_hint_survives_one_dominant_origin(self):
        from backend.mobster.video_discovery_providers import _web_shortlist
        from backend.mobster.video_demand import discovery_candidates
        from backend.mobster.video_watch import target
        items = [{'url':f'https://busy.example.org/watch/{i}','title':'Ocean currents'}
                 for i in range(17)]
        items += [{'url':'https://busy.example.org/series/extra','title':'Ocean currents'},
                  {'url':'https://other.example.org/programmes/one','title':'Ocean currents'},
                  {'url':'https://unrelated.example.org/programmes/two','title':'Ocean breeze'}]
        hits = _web_shortlist(items,'ocean currents')
        self.assertEqual(len(hits),12)
        self.assertEqual(hits[0]['url'],items[0]['url'])
        self.assertEqual(len([r for r in hits if r['domain']=='busy.example.org']),11)
        hit, = [r for r in hits if r['domain']=='other.example.org']
        self.assertFalse(target(hit['url']))
        self.assertTrue(hit['_web_page_hint'])
        self.assertIn(hit['url'],[r['url'] for r in discovery_candidates('ocean currents',hits,expand=True)])

    def test_backend_wat_delegates_to_authorized_frontier(self):
        from unittest.mock import MagicMock, patch
        from backend.mobster.video_open_web import discover_once
        connect=MagicMock()
        urls=("https://example.org/watch/one","https://unknown.org/programs/ocean",
              "https://www.youtube.com/watch?v=abcdefghijk")
        with patch("backend.mobster.video_demand.reserve",return_value=True), \
             patch("backend.mobster.video_open_web.snapshot_candidates",return_value=urls), \
             patch("backend.mobster.video_crawl_runner.nominate_open_web",return_value=2) as nominate, \
             patch("backend.mobster.video_frontier.enqueue",return_value=1) as enqueue:
            self.assertEqual(discover_once(connect),1)
            nominate.assert_called_once_with(connect.return_value.__enter__.return_value,urls,metadata_evidence=True)
            enqueue.assert_called_once_with(connect.return_value.__enter__.return_value,urls[:2],0,metadata_evidence=True,hint_titles={})
        with patch("backend.mobster.video_demand.reserve",return_value=False), \
             patch("backend.mobster.video_open_web.snapshot_candidates") as acquire:
            self.assertEqual(discover_once(connect),0)
            acquire.assert_not_called()
