import json
import unittest
from verify_video_discovery import probe

class DiscoveryProbeTests(unittest.TestCase):
    def test_wat_probe_counts_only_html_frontier_candidates_and_redacts_errors(self):
        from verify_video_discovery import probe_wat
        from pathlib import Path
        from tempfile import TemporaryDirectory
        url='https://web.example.org/film/one'
        def acquire():
            return [url,url,'https://youtu.be/abcdefghijk','https://web.example.org/watch/one?token=private',
                    'https://web.example.org/videos/clip.mp4','https://web.example.org/news/story']
        with TemporaryDirectory() as tmp:
            path=Path(tmp)/"urls.txt"
            result=probe_wat(acquire=acquire,seed_output=path)
            self.assertEqual(result['publisher_count'],1)
            self.assertEqual(result['candidate_count'],1)
            self.assertFalse(result['indexed'] or result['database_applied'])
            self.assertEqual(path.read_text(),url+'\n')
            with self.assertRaises(FileExistsError):
                probe_wat(acquire=acquire,seed_output=path)
        def failed():
            raise TimeoutError('private')
        error=probe_wat(acquire=failed)
        self.assertEqual(error['error_type'],'TimeoutError')
        self.assertNotIn('private',json.dumps(error))

    def test_independent_probes_and_redacted_output(self):
        def catalogue(path):
            path.write_text(json.dumps({"directory_status":"unavailable"}))
            print(json.dumps({"host":"private.example.org","error_type":"TimeoutError"}))
            return []
        def cdx(work,crawl):
            work.mkdir()
            (work/"cdx-sampling.json").write_text(json.dumps({"blocks_read":1,"status":"ok"}))
            return ["https://example.org/video/one"]
        result=probe("CC-MAIN-2026-47",run_catalogue=catalogue,run_cdx=cdx)
        self.assertEqual(result["federated"]["status"],"source_unavailable")
        self.assertEqual(result["cdx"]["candidate_count"],1)
        self.assertEqual(result["cdx"]["blocks_read"],1)
        self.assertFalse(result["both_sources_produced_candidates"])
        self.assertNotIn("private.example.org",json.dumps(result))
        self.assertNotIn("https://example.org",json.dumps(result))
        self.assertFalse(result["database_applied"])

    def test_latest_failure_does_not_hide_federation(self):
        def resolve():
            raise OSError("unavailable")
        result=probe("latest",run_catalogue=lambda path:[],resolve=resolve)
        self.assertEqual(result["federated"]["status"],"no_candidates")
        self.assertEqual(result["cdx"]["status"],"error")


    def test_federated_only_exports_unique_safe_seeds_without_cdx(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        def catalogue(path):
            return ["https://example.org/video/one","https://example.org/video/one",
                    "https://example.org/blog/one","https://example.org/search?q=video"]
        def unavailable(*args,**kwargs):
            self.fail("CDX must be skipped during backoff")
        with TemporaryDirectory() as tmp:
            output=Path(tmp)/"seeds.txt"
            result=probe("latest",run_catalogue=catalogue,run_cdx=unavailable,
                         resolve=unavailable,federated_only=True,seed_output=output)
            self.assertEqual(result["cdx"]["status"],"skipped")
            self.assertTrue(result["seed_file_written"])
            self.assertEqual(result["unique_candidate_count"],1)
            self.assertEqual(output.read_text(),"https://example.org/video/one\n")
            with self.assertRaises(FileExistsError):
                probe("latest",run_catalogue=catalogue,federated_only=True,seed_output=output)
