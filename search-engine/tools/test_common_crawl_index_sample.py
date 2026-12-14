import gzip
import unittest
from common_crawl_index_sample import paths_from_manifest, sample_paths, choose_partitions, MIB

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

    def test_oversized_first_choice_falls_back_within_budget(self):
        paths=list(range(100))
        probes=[]
        def size_of(path):
            probes.append(path)
            return (400 if path==6 else 700)*MIB
        self.assertEqual(choose_partitions(paths,1,512*MIB,size_of),[(6,400*MIB)])
        self.assertEqual(probes,[50,6])

    def test_reports_measured_minimum_without_downloading(self):
        with self.assertRaisesRegex(ValueError,"Smallest measured total: 700 MiB"):
            choose_partitions(list(range(100)),1,512*MIB,lambda _:700*MIB)

    def test_preferred_spread_kept_when_fitting(self):
        self.assertEqual(choose_partitions(list(range(100)),2,512*MIB,lambda _:200*MIB),
                         [(25,200*MIB),(75,200*MIB)])
