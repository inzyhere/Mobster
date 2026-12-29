"""Official metadata only; no HTTP calls during tests."""
import json
import os
import unittest
from unittest.mock import MagicMock, patch
from backend.mobster.video_dailymotion import CatalogueBatch, parse_videos, search, ttl
from backend.mobster.video_demand import Discovery
from backend.mobster.video_discovery_providers import providers, Provider
from backend.mobster.video_search import identity, rank, rank_discoveries, row

URL = 'https://www.dailymotion.com/video/x123456'

def entry(**kwargs):
    return dict(dict(id='x123456',title='Brakes hit the rim of a bicycle wheel. Wheel alignment',
                url=URL,thumbnail_url='https://s2.dmcdn.net/v/example',duration=663,
                private=False,password_protected=False,published=True,status='published',
                mode='vod',geoblocking=['allow'],description='Rear wheel alignment and adjustment.'),
                **kwargs)

class DirectCatalogueTests(unittest.TestCase):
    def test_public_metadata_without_stream_resolution(self):
        rows=parse_videos({'list':[entry()]})
        self.assertEqual(len(rows),1)
        self.assertEqual(rows[0]['url'],URL)
        self.assertEqual(rows[0]['playback_policy'],'source_page_only')
        for overrides in ({'private':True},{'published':False},{'password_protected':True},
                          {'status':'processing'},{'geoblocking':['allow','US']},
                          {'url':URL+'?private=1'},{'thumbnail_url':'https://evil.example.org/a'},
                          {'mode':'live'},{'duration':0}):
            self.assertEqual(parse_videos({'list':[entry(**overrides)]}),[])
    def test_public_response_cache_ttl(self):
        self.assertEqual(ttl({'Cache-Control':'public, max-age=900'}),120)
        self.assertEqual(ttl({'Cache-Control':'public, max-age=8','Age':'3'}),5)
        self.assertEqual(ttl({'Cache-Control':'public, max-age=900,s-maxage=4'}),4)
        for headers in ({},{'Cache-Control':'private, max-age=900'},
                        {'Cache-Control':'public, max-age=900, no-store'},
                        {'Cache-Control':'public, max-age=900','Vary':'Cookie'},
                        {'Cache-Control':'public, max-age=5','Age':'5'}):
            self.assertEqual(ttl(headers),0)
    def test_direct_search_has_no_key_and_does_not_fetch_media(self):
        opener=MagicMock()
        response=opener.open.return_value.__enter__.return_value
        response.headers={'Cache-Control':'public, max-age=900'}
        response.read.return_value=json.dumps({'list':[entry()]}).encode()
        batch=search('bicycle wheel',opener=opener)
        self.assertIsInstance(batch,CatalogueBatch)
        self.assertEqual(len(batch),1)
        req=opener.open.call_args.args[0]
        self.assertTrue(req.full_url.startswith('https://api.dailymotion.com/videos?'))
        self.assertNotIn('Authorization',req.headers)
        self.assertFalse(search('my home address',opener=opener))
        opener.open.assert_called_once()
    def test_replaces_not_duplicates_metasearch(self):
        with patch.dict(os.environ,{'MOBSTER_FREE_URL_DISCOVERY':'searxng','MOBSTER_DAILYMOTION_DIRECT_ENABLED':'true'},clear=True):
            self.assertEqual([p.name for p in providers(public_index=True)],['dailymotion','sepia','archive'])
            self.assertEqual([p.name for p in providers(public_index=False)],['sepia','archive'])
    def test_cache_expiry_and_durable_exclusions(self):
        service=Discovery(None,b'x'*32,sources=(),public_index=True)
        self.addCleanup(service.close)
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(False,)
        cur.fetchall.return_value=[]
        with patch('backend.mobster.video_demand.time.monotonic',return_value=10) as clock:
            service.remember_catalogue(service._fingerprint('bicycle wheel'), CatalogueBatch(parse_videos({'list':[entry()]}),20))
            self.assertEqual(len(service.recent_catalogue(db,'bicycle wheel')),1)
            self.assertFalse(service.recent_catalogue(db,'different subject'))
            cur.fetchall.return_value=[(identity(URL),)]
            self.assertFalse(service.recent_catalogue(db,'bicycle wheel'))
            cur.fetchall.return_value=[]
            cur.fetchone.return_value=(True,)
            self.assertFalse(service.recent_catalogue(db,'bicycle wheel'))
            clock.return_value=21
            self.assertFalse(service.recent_catalogue(db,'bicycle wheel'))
    def test_long_query_related_evidence_is_not_exact(self):
        q='bicycle rear wheel wobble only when brake applied after rain why'
        hit=parse_videos({'list':[entry()]})[0]
        rs=rank_discoveries(q,[hit])
        self.assertEqual([v['match_quality'] for v in rs],['related'])
        self.assertEqual(rs[0]['relevance_tier'],21)
        vague=row('Brakes hit the rim of a bicycle wheel','https://example.org/watch/1',provider='hint')
        self.assertFalse(rank_discoveries(q,[vague]))
        spam=parse_videos({'list':[entry(title='Bicycle rear wheel brake unboxing discount')]})[0]
        self.assertFalse(rank_discoveries(q,[spam]))
        self.assertFalse(rank_discoveries('some bicycle rear wheel wobble without brake after rain', [hit]))
        other=row('Street food in Lima','https://example.org/watch/2', provider='verified')
        other['_publisher_description']='Food and travel'
        self.assertFalse(rank_discoveries('porto street food',[other]))
    def test_dispatch_to_refresh_without_watch_job_or_storing_query_text(self):
        from concurrent.futures import Future
        from backend.mobster.search_gateway import SearchGateway
        from urllib.parse import urlencode
        import time
        q='bicycle rear wheel wobble only when brake applied after rain why'
        future=Future()
        batch=CatalogueBatch(parse_videos({'list':[entry()]}),time.monotonic()+100)
        future.set_result(batch)
        connect=MagicMock()
        db=connect.return_value.__enter__.return_value
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchone.return_value=(False,)
        cur.fetchall.return_value=[]
        provider=Provider('dailymotion',lambda _:batch,8)
        service=Discovery(connect,b'x'*32,sources=(provider,),public_index=True)
        self.addCleanup(service.close)
        key=service._fingerprint(q)
        with patch.object(service,'_dispatch_inputs',return_value={future:provider}), \
             patch.object(service,'prioritize',return_value=0), \
             patch.object(service,'renew',return_value=True), \
             patch.object(service,'done'), \
             patch('backend.mobster.video_demand.enqueue') as enqueue:
            self.assertEqual(service.discover(key,None,q),'partial')
            enqueue.assert_not_called()
        self.assertNotIn(q, repr(service._recent_catalogue))
        gateway=SearchGateway(None,enabled=True,public_index=True,
            discovery=service,index_connection_factory=connect,rust_enabled=False)
        with patch.object(service,'progress',return_value=('partial',None)), \
             patch('backend.mobster.video_index.search_index',return_value=([],False)):
            body=json.loads(gateway({'PATH_INFO':'/search','REQUEST_METHOD':'GET',
                'QUERY_STRING':urlencode({'q':q,'kind':'refresh'})},MagicMock())[0])
        self.assertEqual([r['url'] for r in body['results']],[URL])
        self.assertEqual(body['results'][0]['match_quality'],'related')
        self.assertNotIn('_publisher_description',body['results'][0])
    def test_related_diagnostic_does_not_rank_product_ads(self):
        q='car windshield wipers judder after replacing rubber blades why'
        offers=[
            'The Mailman - Wiper Blades, Windshield wipers, Car Wiper',
            'Top 5 Wiper Blade Refills (Must Have!) Car Windshield Wiper Rubber Blades',
            'Why Everyone Is Buying Rear Wiper Blades For Clear Visibility',
        ]
        for title in offers:
            hit=row(title,'https://example.org/watch/2',provider='verified')
            hit['_publisher_description']='Car windshield wipers rubber blades replacement rear wiper.'
            self.assertFalse(rank_discoveries(q,[hit]),title)
        advice=row('How to fix windshield wiper judder after blade replacement',
                   'https://example.org/watch/3',provider='verified')
        advice['_publisher_description']='Car rubber blades judder and replacing the windshield wipers.'
        self.assertTrue(rank_discoveries(q,[advice]))
