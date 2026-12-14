import json
import sys
import unittest
from unittest.mock import patch

sys.path.insert(0, "app/src/main/python")
import feed_bridge
import social_video


class SocialVideoTests(unittest.TestCase):
    def test_identities(self):
        for raw, canonical, key in (
            ("https://www.instagram.com/user/reels/AB_c1/?utm=abc", "https://www.instagram.com/reel/AB_c1/", "instagram:AB_c1"),
            ("https://instagram.com/p/ABC", "https://www.instagram.com/p/ABC/", "instagram:ABC"),
            ("https://facebook.com/creator/videos/173/", "https://www.facebook.com/watch/?v=173", "facebook:173"),
            ("https://m.facebook.com/watch/?v=173&ref=abc", "https://www.facebook.com/watch/?v=173", "facebook:173"),
            ("https://www.facebook.com/reel/173", "https://www.facebook.com/reel/173", "facebook:173"),
            ("https://twitter.com/creator/status/9320?x=1", "https://x.com/creator/status/9320", "x:9320"),
        ):
            self.assertEqual(social_video.canonical(raw)[1:], (canonical, key))
        for raw in ("https://x.com@elsewhere.net/c/status/123", "https://x.com:456/a/status/123",
                    "https://facebook.com/watch?v=1&v=2", "https://facebook.com/creator",
                    "https://instagram.com/stories/user/1", "https://evil.instagram.com/p/123",
                    "https://instagram.com/p/%2e%2e", "file:///proc", "https://x.com/a/status/0/photo/1"):
            self.assertIsNone(social_video.canonical(raw))

    def test_eligibility(self):
        media = {"url":"https://video.example/clip.mp4","vcodec":"avc1"}
        for field in (dict(availability="private"), dict(availability="needs_auth"),
                      dict(has_drm=True), dict(is_private=True), dict(age_limit=18),
                      dict(is_live=True), dict(vcodec="none")):
            self.assertIsNone(social_video.first_video({**media, **field}))
        self.assertIsNone(social_video.first_video(dict(entries=[media],availability="private")))
        self.assertIsNone(social_video.first_video(dict(url="https://pbs.twimg.com/only-a-photo.jpg")))
        self.assertIsNone(social_video.first_video(dict(url="https://example.com/audio.mp3")))
        self.assertIsNone(social_video.first_video(dict(formats=[dict(media,has_drm=True)])))
        self.assertEqual(social_video.first_video(dict(entries=[media])),media)

    def test_metadata_cache_never_carries_playback_grants(self):
        entry = dict(title="Public video", uploader="creator", uploader_id="82", duration=20,
            availability="public", thumbnail="https://img.example/thumb.jpg",
            formats=[dict(url="https://video.example/temporary.mp4",height=1280,width=720,vcodec="avc1")],
            http_headers={"Cookie":"must-be-removed"})
        with patch.object(social_video.yt_dlp,"YoutubeDL") as ydl:
            ydl.return_value.__enter__.return_value.extract_info.return_value = entry
            record = social_video.metadata(social_video.canonical("https://x.com/creator/status/91"))
            opts = ydl.call_args.args[0]
            self.assertEqual(opts["extractor_args"]["twitter"]["api"],["syndication"])
            self.assertFalse(opts["geo_bypass"])
            self.assertNotIn("temporary",json.dumps(record))
            self.assertNotIn("Cookie",json.dumps(record))
            self.assertEqual(record["aspect_ratio"],720/1280)
            self.assertEqual(record["uploader_id"],"82")

    def test_index_and_direct_share_normalization(self):
        for domain, url in (("instagram.com","https://www.instagram.com/p/AbCd/"),
                            ("facebook.com","https://www.facebook.com/creator/videos/876/"),
                            ("x.com","https://twitter.com/creator/status/779")):
            label = social_video.DOMAINS[domain]
            parsed = feed_bridge._parse_public_search_results(f'<a href="{url}">Public clip</a>',label,domain,1)
            self.assertEqual(len(parsed),1)
            identity = social_video.canonical(url)
            row = dict(id=identity[2], webpage_url=identity[1], platform=label, duration=22,
                       height=1200,width=720,title="Public clip",uploader_id="user")
            with patch.object(social_video,"metadata",return_value=row), patch.object(
                    feed_bridge,"_fetch_indexed_platform_page",return_value=parsed):
                actual = feed_bridge._fetch_platform_page("websearch",label,domain,"clip","shorts",0,2)
                direct = json.loads(feed_bridge.search_videos(url,6,0,"{}","social","{}"))
                self.assertEqual(actual[0]["webpage_url"],direct["videos"][0]["url"])
                self.assertTrue(direct["videos"][0]["is_short"])
                self.assertEqual(direct["videos"][0]["channel_id"],"user")

    def test_discovery_isolates_failed_provider_and_keeps_cursor(self):
        urls = {"Instagram":"https://www.instagram.com/reel/Test12/",
                "Facebook":"https://www.facebook.com/reel/1283",
                "X":"https://x.com/creator/status/135789"}
        def index(label,domain,term,count,offset):
            if label == "Facebook":
                raise RuntimeError("unavailable")
            return [{"webpage_url":urls[label]}]
        def project(identity):
            return dict(id=identity[2],webpage_url=identity[1],title="City gardens",
                        uploader="Gardener",channel_id="id",height=1280,width=720,duration=15,
                        thumbnail="https://img.example/thumb.jpg",extractor_key=social_video.DOMAINS[identity[0]])
        with patch.object(feed_bridge,"_fetch_indexed_platform_page",side_effect=index), patch.object(
                social_video,"metadata",side_effect=project):
            result=json.loads(feed_bridge.search_videos("city gardens",6,0,"{}","social","{}"))
        self.assertEqual(set(result["sources"]),{"Instagram","X"})
        self.assertTrue(result["has_more"])
        self.assertEqual(result["providerContinuation"]["positions"],{"Instagram:main":1,"X:main":1})
        self.assertTrue(any("Facebook" in msg for msg in result["provider_errors"]))

    def test_social_continuation_uses_inspected_batch_size(self):
        calls = []
        def fetch(prefix, label, domain, query, surface, offset, count):
            calls.append((domain,offset,count))
            return []
        with patch.object(feed_bridge, "_fetch_platform_page", side_effect=fetch), patch.object(
                feed_bridge, "_provider_is_cooling_down",return_value=False):
            page = json.loads(feed_bridge.search_videos("popular videos",6,0,"{}","social","{}"))
            feed_bridge.search_videos("popular videos",6,1,"{}","social",json.dumps(page["providerContinuation"]))
        self.assertCountEqual(calls, [(d,offset,2) for d in social_video.DOMAINS for offset in [0,2]])

    def test_playback_uses_fresh_stream_and_no_caller_credentials(self):
        url="https://twitter.com/creator/status/135789"
        with patch.object(social_video.yt_dlp,"YoutubeDL") as client:
            extract = client.return_value.__enter__.return_value.extract_info
            extract.side_effect = [dict(title="City gardens",formats=[dict(url=f"https://video.twimg.com/{n}.mp4",
                protocol="https",ext="mp4",vcodec="avc1",acodec="aac",height=720)]) for n in (1,2)]
            for n in (1,2):
                result=json.loads(feed_bridge.resolve_playback_url(url,headers_json='{"Cookie":"private","Authorization":"private"}'))
                self.assertEqual(result["url"],f"https://video.twimg.com/{n}.mp4")
                self.assertNotIn("private",str(client.call_args))
                self.assertNotIn("private",str(result))
                self.assertEqual(extract.call_args.args[0],"https://x.com/creator/status/135789")
