import json
import unittest

from common_crawl_cdx_manifest import normalize_host, parse_cdx_line, query_url


class CommonCrawlCdxTests(unittest.TestCase):
    def test_normalizes_host_and_idn(self):
        self.assertEqual(normalize_host("Example.COM."), "example.com")
        self.assertEqual(normalize_host("bücher.de"), "xn--bcher-kva.de")

    def test_rejects_unsafe_hosts(self):
        for host in ("https://example.com", "user@example.com", "localhost", "127.0.0.1", "example..com", "-bad.com"):
            with self.subTest(host=host), self.assertRaises(ValueError):
                normalize_host(host)

    def test_parses_valid_cdx_record(self):
        record = {
            "url": "https://example.com/page",
            "filename": "crawl-data/CC-MAIN-2026-47/segments/a/warc/file.warc.gz",
            "offset": "10",
            "length": "100",
        }
        self.assertEqual(
            parse_cdx_line(json.dumps(record)),
            (record["url"], record["filename"], 10, 100),
        )

    def test_rejects_unsafe_warc_paths_and_ranges(self):
        base = {
            "url": "https://example.com/",
            "filename": "crawl-data/CC-MAIN-2026-47/segments/a/warc/file.warc.gz",
            "offset": "0",
            "length": "10",
        }
        for changes in (
            {"filename": "crawl-data/../private.warc.gz"},
            {"filename": "crawl-data/a?x.warc.gz"},
            {"offset": "-1"},
            {"length": "0"},
            {"length": str(12 * 1024 * 1024 + 1)},
        ):
            with self.subTest(changes=changes):
                self.assertIsNone(parse_cdx_line(json.dumps(base | changes)))

    def test_query_is_bounded_and_requests_html(self):
        url = query_url("CC-MAIN-2026-47", "*.example.com/*", 25)
        self.assertIn("limit=25", url)
        self.assertIn("filter=status%3A200", url)
        self.assertIn("filter=mime%3Atext%2Fhtml", url)


if __name__ == "__main__":
    unittest.main()
