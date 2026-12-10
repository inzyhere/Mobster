import gzip
import tempfile
import unittest
from pathlib import Path

from common_crawl_host_seeds import CRAWL_RE, load_paths, sql_string


class CommonCrawlSeedTests(unittest.TestCase):
    def test_loads_relative_parquet_paths(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "paths.txt"
            path.write_text("projects/host-index-testing/v2/crawl=CC-MAIN-2025-13/part.parquet\n", encoding="utf-8")
            self.assertEqual(
                load_paths(path),
                ["https://data.commoncrawl.org/projects/host-index-testing/v2/crawl=CC-MAIN-2025-13/part.parquet"],
            )

    def test_loads_gzip_manifest(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "paths.gz"
            with gzip.open(path, "wt", encoding="utf-8") as stream:
                stream.write("projects/host-index-testing/v2/part.parquet\n")
            self.assertEqual(len(load_paths(path)), 1)

    def test_rejects_path_traversal_and_absolute_paths(self):
        for unsafe in ("../private.parquet", "/absolute/file.parquet", "safe/../private.parquet"):
            with self.subTest(unsafe=unsafe), tempfile.TemporaryDirectory() as directory:
                path = Path(directory) / "paths.txt"
                path.write_text(unsafe + "\n", encoding="utf-8")
                with self.assertRaises(ValueError):
                    load_paths(path)

    def test_crawl_identifier_is_strict(self):
        self.assertIsNotNone(CRAWL_RE.fullmatch("CC-MAIN-2025-13"))
        self.assertIsNone(CRAWL_RE.fullmatch("CC-MAIN-2025-13/../../"))
        self.assertIsNone(CRAWL_RE.fullmatch("latest"))

    def test_sql_string_escapes_quotes(self):
        self.assertEqual(sql_string("a'b"), "'a''b'")


if __name__ == "__main__":
    unittest.main()
