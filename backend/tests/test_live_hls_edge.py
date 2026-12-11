import unittest
from datetime import datetime, timezone, timedelta
from backend.mobster.live_hls_edge import LiveHlsEdge, validate_playlist

ROOM = "11111111-1111-4111-8111-111111111111"
NOW = datetime(2026,12,11,tzinfo=timezone.utc)
TOKEN = "a"*43

class LiveHlsEdgeTests(unittest.TestCase):
    def setUp(self):
        self.calls = []
        self.status = 200
        self.expiry = NOW+timedelta(seconds=30)
        def auth(url,headers,body):
            self.assertTrue(url.endswith("/authorize/view"))
            self.calls.append(("auth",body))
            return self.status, {"allowed":True,"roomId":ROOM,"purpose":"view","expiresAt":self.expiry.isoformat()}
        def media(room,name,password):
            self.calls.append(("media",name))
            return 200,b"#EXTM3U\n#EXT-X-MAP:URI=\"init.mp4\"\n#EXTINF:2,\nseg-1.mp4\n" if name.endswith(".m3u8") else b"segment"
        self.edge = LiveHlsEdge(ROOM,"https://example.org","b"*43,"c"*43",auth,media,lambda:NOW)

    def request(self,name="index.m3u8",token=TOKEN,**extras):
        response = []
        env = {"REQUEST_METHOD":"GET","PATH_INFO":"/hls/"+ROOM+"/"+name,"HTTP_AUTHORIZATION":"Bearer "+token,**extras}
        body = b"".join(self.edge(env,lambda status,headers:response.append((status,dict(headers)))))
        return response[0],body

    def test_manifest_and_segment_each_authorize(self):
        (status,headers),body=self.request()
        self.assertEqual(status,"200 OK")
        self.assertEqual(headers["Cache-Control"],"private, no-store")
        self.assertIn(b"seg-1.mp4",body)
        self.assertEqual(self.request("seg-1.mp4")[0][0],"200 OK")
        self.assertEqual([c[0] for c in self.calls],["auth","media","auth","media"])

    def test_denied_expired_and_unavailable_never_fetch(self):
        for code,expected in ((401,"403 Forbidden"),(429,"429 Too Many Requests"),(503,"503 Service Unavailable")):
            self.status=code
            self.assertEqual(self.request()[0][0],expected)
        self.status=200
        self.expiry=NOW
        self.assertEqual(self.request()[0][0],"403 Forbidden")
        self.assertTrue(all(c[0]=="auth" for c in self.calls))

    def test_rejects_paths_query_and_missing_grant(self):
        for path in ("../index.m3u8","a/b.mp4","http://host/a.mp4","a%2fb.mp4"):
            self.assertEqual(self.request(path)[0][0],"404 Not Found")
        self.assertEqual(self.request(QUERY_STRING="token=x")[0][0],"400 Bad Request")
        self.assertEqual(self.request(HTTP_RANGE="bytes=0-1")[0][0],"400 Bad Request")
        self.assertEqual(self.request(token="")[0][0],"401 Unauthorized")
        self.assertFalse(self.calls)

    def test_playlist_never_references_external_or_other_room(self):
        for line in ("https://example.org/a.mp4","../a.mp4","a.mp4?x=1",
                     '#EXT-X-MAP:URI="https://example.org/init.mp4"',
                     '#EXT-X-KEY:METHOD=AES-128,URI="key.mp4"',
                     '#EXT-X-MEDIA:TYPE=AUDIO,URI="../audio.m3u8"'):
            with self.assertRaises(ValueError):
                validate_playlist(("#EXTM3U\n"+line+"\n").encode())
