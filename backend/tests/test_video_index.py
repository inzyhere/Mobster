import unittest
from unittest.mock import MagicMock
from backend.mobster.video_index import parse_sitemap,search_index

SITEMAP=b'''<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9" xmlns:video="http://www.google.com/schemas/sitemap-video/1.1">
<url><loc>https://example.org/watch/1</loc><video:video><video:title>Suits S01E06</video:title><video:thumbnail_loc>https://example.org/img.jpg</video:thumbnail_loc><video:player_loc>https://example.org/player/1</video:player_loc><video:duration>2418</video:duration></video:video></url>
<url><loc>https://elsewhere.org/watch/2</loc><video:video><video:title>Different owner</video:title><video:thumbnail_loc>https://example.org/img.jpg</video:thumbnail_loc><video:player_loc>https://example.org/player/2</video:player_loc></video:video></url>
<url><loc>https://example.org/blog/3</loc><video:video><video:title>Blog</video:title><video:thumbnail_loc>https://example.org/img.jpg</video:thumbnail_loc><video:player_loc>https://example.org/player/3</video:player_loc></video:video></url>
</urlset>'''

class VideoIndexTests(unittest.TestCase):
    def test_sitemap_only_same_publisher_video_metadata(self):
        docs=parse_sitemap(SITEMAP,"https://example.org/video-sitemap.xml")
        self.assertEqual(len(docs),1)
        self.assertEqual(docs[0][4],"Suits S01E06")
        self.assertEqual(docs[0][6],2418)
        self.assertEqual(docs[0][-2:],(1,6))
        self.assertNotIn("player/1",str(docs))

    def test_reject_dtd(self):
        with self.assertRaises(ValueError):
            parse_sitemap(b"<!DOCTYPE urlset>"+SITEMAP,"https://example.org/video-sitemap.xml")

    def test_query_filters_episode_before_pagination(self):
        db=MagicMock()
        cur=db.cursor.return_value.__enter__.return_value
        cur.fetchall.return_value=[("Suits S01E06","https://example.org/watch/1","https://example.org/img.jpg",2418,None)]
        result,more=search_index(db,"Suits season 1 episode 6",0,10)
        self.assertEqual(len(result),1)
        self.assertFalse(more)
        self.assertEqual(cur.execute.call_args.args[1],("suits",1,1,6,1,6,"suits",11,0))
