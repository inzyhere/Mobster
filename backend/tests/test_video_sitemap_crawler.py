import gzip
import unittest
from backend.mobster.video_sitemap_crawler import harvest,robots_policy,decode_xml,public_addresses,PublisherHTTPError
from unittest.mock import patch

ORIGIN="https://example.org"
ROBOTS=b"User-agent: *\nDisallow: /private/\nDisallow: /*blocked$\nSitemap: https://example.org/maps.xml\n"
INDEX=b'<sitemapindex xmlns="http://www.sitemaps.org/schemas/sitemap/0.9"><sitemap><loc>https://example.org/videos.xml</loc></sitemap><sitemap><loc>https://other.org/videos.xml</loc></sitemap></sitemapindex>'
VIDEO=b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:v="http://www.google.com/schemas/sitemap-video/1.1"><url><loc>https://example.org/watch/one</loc><v:video><v:title>Moon</v:title><v:thumbnail_loc>https://example.org/img.jpg</v:thumbnail_loc><v:player_loc>https://example.org/player/one</v:player_loc></v:video></url><url><loc>https://example.org/private/two</loc><v:video><v:title>Private</v:title><v:thumbnail_loc>https://example.org/img.jpg</v:thumbnail_loc><v:player_loc>https://example.org/player/two</v:player_loc></v:video></url></urlset>'

class PublisherTransportTests(unittest.TestCase):
    def fetch(self,body,*,encoding='gzip',limit=1024,headers=None,watch=False):
        from email.message import Message
        from io import BytesIO
        from backend.mobster.video_sitemap_crawler import fetch
        data=BytesIO(body)
        with patch('backend.mobster.video_sitemap_crawler.public_addresses',return_value=['93.184.216.34']), \
             patch('backend.mobster.video_sitemap_crawler.PinnedHTTPS') as https:
            connection=https.return_value
            response=connection.getresponse.return_value
            response.headers=Message()
            response.headers['Content-Type']='text/html' if watch else 'text/plain'
            response.headers['Content-Encoding']=encoding
            for name,value in (headers or {}).items():
                response.headers[name]=value
            response.status=200
            response.getheader.side_effect=response.headers.get
            response.read1.side_effect=lambda size:data.read(min(11,size))
            try:
                result=fetch(ORIGIN+('/watch/1' if watch else '/robots.txt'),ORIGIN,limit,watch=watch)
                if watch and not result:
                    response.read1.assert_not_called()
                return result
            finally:
                connection.close.assert_called_once()

    def test_compressed_robots_watch_html_and_identity(self):
        policy=self.fetch(gzip.compress(ROBOTS),encoding='GZip')
        self.assertFalse(robots_policy(policy)[0](ORIGIN+'/private/1'))
        html=b'<html>'+b'a'*1011+b'</html>'
        self.assertEqual(self.fetch(gzip.compress(html),watch=True),html)
        self.assertEqual(self.fetch(html,encoding='identity',watch=True),html)

    def test_reject_incomplete_or_ambiguous_transfers(self):
        payload=gzip.compress(ROBOTS)
        for raw in (b'',payload[:-1],payload+b'x',payload+payload,payload[:-6]+b'broken',ROBOTS):
            with self.subTest(size=len(raw)),self.assertRaises(ValueError):
                self.fetch(raw)
        for coding in ('br','gzip, identity','gzip, gzip'):
            with self.assertRaises(ValueError):
                self.fetch(payload,encoding=coding)
        with self.assertRaises(ValueError):
            self.fetch(ROBOTS,encoding='identity',headers={'Content-Length':str(len(ROBOTS)+1)})

    def test_compressed_and_expanded_bodies_have_independent_limits(self):
        compressed=gzip.compress(b'a'*1000000)
        self.assertLess(len(compressed),2048)
        with self.assertRaises(ValueError):
            self.fetch(compressed,limit=2048)
        with self.assertRaises(ValueError):
            self.fetch(gzip.compress(b'x'*10),limit=20)
        with self.assertRaises(ValueError):
            self.fetch(b'a'*21,limit=20,encoding='identity')

    def test_opt_outs_precede_decompression(self):
        for headers in ({'X-Robots-Tag':'noindex'},{'Cache-Control':'private'},
                        {'Cache-Control':'no-store'}):
            self.assertEqual(self.fetch(b'invalid gzip',watch=True,headers=headers),b'')

    def test_eof_after_deadline_cannot_complete_a_response(self):
        from backend.mobster.video_sitemap_crawler import read_publisher_body
        from unittest.mock import Mock
        response=Mock()
        response.getheader.side_effect={}.get
        response.read1.return_value=b''
        with patch('backend.mobster.video_sitemap_crawler.time.monotonic',side_effect=[19,21]):
            with self.assertRaises(TimeoutError):
                read_publisher_body(response,1024,20)


class CrawlTests(unittest.TestCase):
    def test_opaque_declared_video_only_nominates_safe_unambiguous_page(self):
        opaque=VIDEO.replace(b'/watch/one',b'/programme/173')
        restricted=opaque.replace(b'<v:title>Moon',b'<v:restriction>US</v:restriction><v:title>Moon')
        for source,valid in ((opaque,True),(restricted,False),
                (opaque.replace(b'/programme/173',b'/programme/173?token=abc'),False),
                (opaque.replace(b'/programme/173',b'/category/173'),False),
                (opaque.replace(b'/programme/173',b'/programme/blocked'),False),
                (opaque.replace(b'/programme/173',b'/programme/173.mp4'),False),
                (opaque.replace(b'</urlset>',restricted[restricted.index(b'<url>'):]),False)):
            with self.subTest(source=source):
                strong,weak={},[]
                docs,*_=harvest(ORIGIN,fetcher=lambda u,*_:ROBOTS if u.endswith('robots.txt') else source,
                                sleeper=lambda _:None,on_video_candidates=strong.update,
                                on_weak_candidates=weak.extend)
                self.assertEqual((docs,weak),([],[]))
                self.assertEqual(strong,{ORIGIN+'/programme/173':'Moon'} if valid else {})

    def test_bounded_resume_and_no_cross_host(self):
        calls=[]
        def get(url,origin,limit):
            calls.append(url)
            return {ORIGIN+"/robots.txt":ROBOTS,ORIGIN+"/maps.xml":INDEX,
                    ORIGIN+"/videos.xml":gzip.compress(VIDEO)}[url]
        docs,pending,seen,n=harvest(ORIGIN,fetcher=get,sleeper=lambda _:None,max_maps=1)
        self.assertEqual(docs,[])
        self.assertEqual(pending,[ORIGIN+"/videos.xml"])
        docs,pending,seen,n=harvest(ORIGIN,pending,seen,fetcher=get,sleeper=lambda _:None,max_maps=1)
        self.assertEqual([d[4] for d in docs],["Moon"])
        self.assertFalse(pending)
        self.assertNotIn("https://other.org/videos.xml",calls)

    def test_failure_preserves_frontier(self):
        def get(url,origin,limit):
            if url.endswith("robots.txt"): return ROBOTS
            raise OSError("unavailable")
        docs,pending,seen,n=harvest(ORIGIN,fetcher=get,sleeper=lambda _:None)
        self.assertEqual(pending,[ORIGIN+"/maps.xml"])
        self.assertEqual(n,1)
        self.assertFalse(docs)

    def test_robots_denials(self):
        allowed,_,_=robots_policy(ROBOTS)
        self.assertFalse(allowed(ORIGIN+"/private/video"))
        self.assertFalse(allowed(ORIGIN+"/some/blocked"))
        self.assertFalse(allowed(ORIGIN+"/%70rivate/video"))
        self.assertTrue(allowed(ORIGIN+"/watch/one"))

    def test_encoded_robots_rules_do_not_block_unrelated_urls(self):
        raw = (b'User-agent: *\nDisallow: /%70rivate/\n'
               b'Disallow: /*%3Fsecret\nDisallow: /encoded%2Fresource$\n')
        allowed,_,_=robots_policy(raw)
        self.assertFalse(allowed(ORIGIN+'/private/movie'))
        self.assertFalse(allowed(ORIGIN+'/encoded%2fresource'))
        self.assertTrue(allowed(ORIGIN+'/watch/public'))
        self.assertTrue(allowed(ORIGIN+'/encoded/resource'))
        with self.assertRaises(ValueError):
            robots_policy(b'User-agent: *\nDisallow: /bad%Z1')

    def test_transport_accepts_only_unrestricted_indexing_headers(self):
        from email.message import Message
        from unittest.mock import MagicMock
        from backend.mobster.video_sitemap_crawler import fetch,retention_header_permits
        for header in (None,'index, follow','all, max-image-preview: large',
                       'MAX-SNIPPET: -1, max-video-preview:-1'):
            self.assertTrue(retention_header_permits(header))
        for header in ('index, noindex','nofollow','none','nosnippet','noimageindex',
                       'noarchive','unavailable_after: 1 Jan 2027','max-snippet:12',
                       'max-image-preview:standard','unknown','googlebot: noindex',
                       'all, max-video-preview:0'):
            self.assertFalse(retention_header_permits(header))
        for header, cache, expected in (
                ('index, follow','public',b'<html></html>'),
                ('max-image-preview:large','public',b'<html></html>'),
                ('all, noindex','public',b''),
                ('index','private',b''),('index','no-store',b'')):
            with self.subTest(header=header,cache=cache), \
                 patch('backend.mobster.video_sitemap_crawler.public_addresses',return_value=['93.184.216.34']), \
                 patch('backend.mobster.video_sitemap_crawler.PinnedHTTPS') as pinned:
                response=MagicMock()
                response.status=200
                response.headers=Message()
                response.headers['Content-Type']='text/html'
                response.headers['Cache-Control']=cache
                response.headers['X-Robots-Tag']=header
                response.getheader.side_effect=lambda key,default=None:response.headers.get(key,default)
                response.read1.side_effect=[b'<html></html>',b'']
                pinned.return_value.getresponse.return_value=response
                self.assertEqual(fetch(ORIGIN+'/watch/one',ORIGIN,1000,watch=True),expected)
                self.assertEqual(response.read1.called,bool(expected))
                pinned.return_value.close.assert_called_once()

    def test_reject_entities(self):
        with self.assertRaises(ValueError): decode_xml(b"<!DOCTYPE a><a/>")

    @patch("backend.mobster.video_sitemap_crawler.socket.getaddrinfo")
    def test_mixed_private_dns_rejected(self,dns):
        dns.return_value=[(2,1,6,"",("93.184.216.34",443)),(2,1,6,"",("127.0.0.1",443))]
        with self.assertRaises(ValueError): public_addresses("example.org")

    def test_diagnostics_distinguish_http_failure_and_preserve_retry(self):
        events=[]
        def get(url,origin,limit):
            if url.endswith("robots.txt"): return ROBOTS
            raise PublisherHTTPError(301,"https://example.org/new.xml?secret=private")
        docs,pending,seen,n=harvest(ORIGIN,fetcher=get,sleeper=lambda _:None,on_diagnostic=events.append)
        self.assertEqual(pending,[ORIGIN+"/maps.xml"])
        self.assertEqual(events[-1],{"host":"example.org","stage":"sitemap_fetch",
            "error_type":"PublisherHTTPError","http_status":301,"redirect_offered":True})
        self.assertNotIn("secret",str(events))

    def test_diagnostics_distinguish_malformed_xml(self):
        events=[]
        def get(url,origin,limit):
            return ROBOTS if url.endswith("robots.txt") else b"<not-closed>"
        harvest(ORIGIN,fetcher=get,sleeper=lambda _:None,on_diagnostic=events.append)
        self.assertEqual(events[-1]["stage"],"sitemap_xml")
        self.assertEqual(events[-1]["error_type"],"ParseError")

    def test_missing_sitemap_does_not_block_other_sitemaps(self):
        events=[]
        robots=ROBOTS+b"Sitemap: https://example.org/videos.xml\n"
        def get(url,origin,limit):
            if url.endswith("robots.txt"): return robots
            if url.endswith("maps.xml"): raise PublisherHTTPError(404)
            return VIDEO
        docs,pending,seen,n=harvest(ORIGIN,fetcher=get,sleeper=lambda _:None,on_diagnostic=events.append)
        self.assertEqual([d[4] for d in docs],["Moon"])
        self.assertEqual(n,2)
        self.assertEqual(pending,[])
        self.assertIn(ORIGIN+"/maps.xml",seen)
        self.assertTrue(any(e.get("http_status")==404 for e in events))


    def test_validated_dual_stack_fallback_keeps_tls_hostname(self):
        from unittest.mock import MagicMock
        from backend.mobster.video_sitemap_crawler import PinnedHTTPS
        ipv6="2606:4700::1111"
        ipv4="93.184.216.34"
        with patch("backend.mobster.video_sitemap_crawler.socket.getaddrinfo",
            return_value=[(10,1,6,"",(ipv6,443,0,0)),(2,1,6,"",(ipv4,443))]):
            addresses=public_addresses("example.org")
        self.assertEqual(addresses,[ipv6,ipv4])
        raw=MagicMock()
        with patch("backend.mobster.video_sitemap_crawler.socket.create_connection",
                   side_effect=[TimeoutError(),raw]) as tcp, \
             patch("backend.mobster.video_sitemap_crawler.ssl.create_default_context") as context:
            connection=PinnedHTTPS("example.org",addresses)
            connection.connect()
            self.assertEqual(tcp.call_count,2)
            context.return_value.wrap_socket.assert_called_once_with(raw,server_hostname="example.org")

    def test_tls_error_never_retries_another_address(self):
        import ssl
        from unittest.mock import MagicMock
        from backend.mobster.video_sitemap_crawler import PinnedHTTPS
        raw=MagicMock()
        with patch("backend.mobster.video_sitemap_crawler.socket.create_connection",return_value=raw) as tcp, \
             patch("backend.mobster.video_sitemap_crawler.ssl.create_default_context") as context:
            context.return_value.wrap_socket.side_effect=ssl.SSLCertVerificationError("invalid certificate")
            connection=PinnedHTTPS("example.org",["93.184.216.34","1.1.1.1"])
            with self.assertRaises(ssl.SSLCertVerificationError):
                connection.connect()
            tcp.assert_called_once()
            raw.close.assert_called_once()


    def test_plain_sitemap_hints_never_become_import_documents(self):
        hints=[]
        calls=[]
        robots=b"User-agent: *\nDisallow: /private/\n"
        plain=b'<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:v="http://www.google.com/schemas/sitemap-video/1.1"><url><loc>https://example.org/watch/ordinary</loc></url><url><loc>https://example.org/private/video/one</loc></url><url><loc>https://other.org/watch/one</loc></url><url><loc>https://example.org/video/category/one</loc></url><url><loc>https://example.org/watch/restricted</loc><v:video><v:requires_subscription>yes</v:requires_subscription></v:video></url></urlset>'
        def fetch(url,origin,limit):
            calls.append(url)
            return robots if url.endswith("robots.txt") else plain
        docs,pending,seen,n=harvest(ORIGIN,fetcher=fetch,sleeper=lambda _:None,
                                  on_weak_candidates=hints.extend,max_maps=1)
        self.assertEqual(docs,[])
        self.assertEqual(hints,[ORIGIN+"/watch/ordinary"])
        self.assertEqual(calls,[ORIGIN+"/robots.txt",ORIGIN+"/sitemap.xml"])
        calls.clear()
        harvest(ORIGIN,fetcher=fetch,sleeper=lambda _:None,max_maps=1)
        self.assertEqual(calls,[ORIGIN+"/robots.txt"])


    def test_declared_video_is_not_reclassified_as_plain_hint_in_same_harvest(self):
        target=ORIGIN+"/watch/restricted"
        robots=("User-agent: *\nSitemap: "+ORIGIN+"/a.xml\nSitemap: "+ORIGIN+"/b.xml\n").encode()
        def xml(declared):
            inner="<v:video><v:requires_subscription>yes</v:requires_subscription></v:video>" if declared else ""
            return ('<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:v="http://www.google.com/schemas/sitemap-video/1.1"><url><loc>'+target+'</loc>'+inner+'</url></urlset>').encode()
        for first_declared in (True,False):
            hints=[]
            def fetch(url,origin,limit):
                return robots if url.endswith("robots.txt") else xml(first_declared if url.endswith("a.xml") else not first_declared)
            docs,_,_,_=harvest(ORIGIN,fetcher=fetch,sleeper=lambda _:None,
                               on_weak_candidates=hints.extend,max_maps=2)
            self.assertEqual(docs,[])
            self.assertEqual(hints,[])
