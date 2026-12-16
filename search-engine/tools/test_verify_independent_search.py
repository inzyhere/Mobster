from datetime import datetime, timezone, timedelta
from pathlib import Path
import unittest
from unittest.mock import patch

from verify_independent_search import compare_snapshots


class CoverageDeltaTests(unittest.TestCase):
    def test_distinguishes_overlap_reobservations_and_new_domains(self):
        now = datetime.now(timezone.utc)
        past = now - timedelta(days=1)
        snapshots = {
            Path("baseline"): {"old": ("a.org", past),
                               "shared": ("a.org", past)},
            Path("historical"): {"shared": ("a.org", now),
                                 "older": ("b.org", past)},
            Path("current"): {"old": ("a.org", now),
                              "shared": ("a.org", now),
                              "new-on-old": ("b.org", now),
                              "new-on-new": ("c.org", now)},
        }
        with patch("verify_independent_search.snapshot_identities",
                   side_effect=lambda path, now: snapshots[path]):
            report = compare_snapshots(Path("current"),
                                       [Path("baseline"), Path("historical")], now)
        self.assertEqual(report, {
            "baseline_records": 3, "current_records": 4,
            "identities_not_in_baselines": 2, "overlapping_identities": 2,
            "reobserved_identities": 1, "domains_not_in_baselines": ["c.org"],
            "new_identities_on_new_domains": 1,
        })
