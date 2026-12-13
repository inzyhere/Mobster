import gzip
import unittest
from common_crawl_index_sample import paths_from_manifest, sample_paths

class IndexSampleTests(unittest.TestCase):
    def test_manifest_only_selected_warc_subset(self):
        crawl="CC-MAIN-2026-47"
        base=f"cc-index/table/cc-main/warc/crawl={crawl}/"
        a=base+"subset=warc/part-00001-a.parquet"
        b=base+"subset=warc/part-00002-b.parquet"
        raw=gzip.compress("\n".join([b,a,a,base+"subset=robotstxt/part-1.parquet",
                                     base+"subset=warc/part-../x.parquet","https://evil.org/a"]).encode())
        self.assertEqual(paths_from_manifest(raw,crawl),[a,b])

    def test_samples_spread_and_repeatable(self):
        self.assertEqual(sample_paths(list(range(100)),4),[12,37,62,87])
        with self.assertRaises(ValueError):
            sample_paths([1],2)
