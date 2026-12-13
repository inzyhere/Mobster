import unittest
import tempfile
from pathlib import Path
from unittest.mock import MagicMock,patch
from backend.mobster.nasa_video_catalogue import catalogue,harvest,export_catalogue
from backend.mobster.video_index import parse_publisher_catalogue

def item(key="moon_1",kind="video",thumb="https://images-assets.nasa.gov/video/moon/preview.jpg"):
    return {"data":[{"nasa_id":key,"media_type":kind,"title":"Moon video","date_created":"2025-01-01T00:00:00Z"}],
        "links":[{"rel":"preview","render":"image","href":thumb}],
        "href":"https://images-assets.nasa.gov/video/moon/collection.json"}

def payload(items,total=1):
    return {"collection":{"items":items,"metadata":{"total_hits":total}}}

class NasaCatalogueTests(unittest.TestCase):
    def test_video_only_and_no_stream_metadata(self):
        docs,total,count=catalogue(payload([item(),item("audio","audio"),item("bad","video","https://other.org/img.jpg")],3))
        self.assertEqual(len(docs),1)
        self.assertEqual(docs[0][1],"https://images.nasa.gov/details/moon_1")
        self.assertNotIn("collection.json",str(docs))
        self.assertEqual((total,count),(3,3))

    @patch("backend.mobster.nasa_video_catalogue.read_json")
    def test_bounded_pages_and_deduplication(self,read):
        read.side_effect=[payload([item()],100),payload([item()],100)]
        docs,next_page=harvest("moon",pages=2,opener=MagicMock(),sleeper=lambda _:None)
        self.assertEqual(len(docs),1)
        self.assertIsNone(next_page)
        self.assertEqual(read.call_count,2)
        self.assertIn("media_type=video",read.call_args.args[1])

    def test_export_round_trip_and_no_overwrite(self):
        docs,_,_=catalogue(payload([item()]))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"catalogue.json"
            self.assertEqual(export_catalogue(docs,path),1)
            self.assertEqual(parse_publisher_catalogue(path.read_bytes()),docs)
            with self.assertRaises(FileExistsError):
                export_catalogue(docs,path)
