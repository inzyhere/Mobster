import math
import sys
import unittest

sys.path.insert(0, "app/src/main/python")
import two_tower as tower


def tokens(text):
    return str(text or "").lower().split()


def concepts(text):
    return ["Android"] if any(word in text.split() for word in ("kotlin", "compose")) else []


class TwoTowerTests(unittest.TestCase):
    def test_deterministic_bounded_features(self):
        item = {"title": "Kotlin compose"}
        vector = tower.features(item, tokens, concepts)
        self.assertEqual(vector, tower.features(item, tokens, concepts))
        self.assertAlmostEqual(sum(v*v for _, v in vector), 1.)
        self.assertTrue(all(0 <= k < tower.DIM for k, _ in vector))

    def test_cold_start_and_single_class_do_not_promote(self):
        self.assertIsNone(tower.prepare([], tokens, concepts))
        examples = [({"title": "Kotlin"}, 1, 4.)] * 80
        self.assertIsNone(tower.prepare(examples, tokens, concepts))
        self.assertEqual(tower.score({"title": "Kotlin"}, None, tokens, concepts), 0.)

    def test_holdout_requires_both_outcomes(self):
        rows = [({"title": "Kotlin" if i % 2 else "Football"}, 1 if i % 2 else -1, 4.)
                for i in range(40)]
        rows.extend([({"title": "Kotlin"}, 1, 4.)] * tower.HOLDOUT)
        self.assertIsNone(tower.prepare(rows, tokens, concepts))

    def test_projected_scores_are_bounded_and_finite(self):
        weights = tuple(tuple(.1 for _ in range(tower.DIM)) for _ in range(tower.LATENT))
        model = ([.5] * tower.LATENT, weights)
        value = tower.score({"title": "Kotlin"}, model, tokens, concepts)
        self.assertTrue(math.isfinite(value))
        self.assertTrue(-1 <= value <= 1)
        self.assertEqual(tower.score({"title": ""}, model, tokens, concepts), 0.)

    def test_history_uses_only_supplied_prefix(self):
        a = tower.features({"title": "Kotlin"}, tokens, concepts)
        b = tower.features({"title": "Football"}, tokens, concepts)
        rows = ((a, 1), (b, -1))
        history = tower._history(rows[:1])
        self.assertEqual([key for key, _ in history], [key for key, _ in a])
        for (_, actual), (_, expected) in zip(history, a):
            self.assertAlmostEqual(actual, expected)
        self.assertNotEqual(tower._history(rows), a)


if __name__ == "__main__":
    unittest.main()
