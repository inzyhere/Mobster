import unittest
from mobster.recommendation.experiment_assignment import assign


class AssignmentTests(unittest.TestCase):
    secret = b"test-key" * 4

    def test_disabled_and_ineligible_never_enroll(self):
        self.assertIsNone(assign("a", "v1", secret=self.secret))
        self.assertIsNone(assign("a", "v1", secret=self.secret, enabled=True))

    def test_stability_and_allocation_bounds(self):
        args = dict(secret=self.secret, enabled=True, eligible=True)
        self.assertEqual(assign("a", "v1", **args), assign("a", "v1", **args))
        self.assertEqual(assign("a", "v1", treatment_buckets=0, **args), "baseline")
        self.assertEqual(assign("a", "v1", treatment_buckets=10000, **args), "challenger")

    def test_no_weak_secret_or_invalid_allocation(self):
        with self.assertRaises(ValueError):
            assign("a", "v1", secret=b"x", enabled=True, eligible=True)
        with self.assertRaises(ValueError):
            assign("a", "v1", secret=self.secret, enabled=True, eligible=True,
                   treatment_buckets=-1)


if __name__ == "__main__":
    unittest.main()
