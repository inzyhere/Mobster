import sys
import unittest

sys.path.insert(0, "app/src/main/python")
from innertube_music import recommendation_songs


class InnerTubeRecommendationsTests(unittest.TestCase):
    def test_music_only_dedup_and_seed_exclusion(self):
        song = {"videoId": "abcdefghijk", "title": "Song",
                "videoType": "MUSIC_VIDEO_TYPE_ATV", "artists": [{"name": "Artist"}],
                "thumbnail": [{"url": "https://i.ytimg.com/vi/abcdefghijk/default.jpg"}]}
        seed = dict(song, videoId="seed0000000")
        video = dict(song, videoId="video000000", videoType="MUSIC_VIDEO_TYPE_UGC")
        unavailable = dict(song, videoId="unavail0000", isAvailable=False)
        rows = recommendation_songs([seed, song, song, video, unavailable], ["seed0000000"])
        self.assertEqual([row["id"] for row in rows], ["abcdefghijk"])
        self.assertEqual(rows[0]["playbackPolicy"], "source_page_only")
        self.assertTrue(rows[0]["thumbnail"].startswith("https://i.ytimg.com/"))

    def test_home_album_backed_song_not_generic_video(self):
        rows = recommendation_songs([
            {"videoId": "abcdefghijk", "title": "Music", "album": {"name": "Album"}},
            {"videoId": "lmnopqrstuv", "title": "Generic video", "views": "100"}
        ])
        self.assertEqual([row["id"] for row in rows], ["abcdefghijk"])


if __name__ == "__main__":
    unittest.main()
