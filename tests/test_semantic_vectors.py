import sys
import unittest

sys.path.insert(0, "app/src/main/python")
import home_topics
import recommendation_engine as ranker
import semantic_vectors as vectors


def vec(text):
    return vectors.encode(text, ranker._tokens, home_topics._match)


class SemanticVectorsTests(unittest.TestCase):
    def test_curated_synonyms_match_without_shared_words(self):
        self.assertGreater(vectors.cosine(vec("Kotlin"), vec("Jetpack Compose")), .5)
        self.assertEqual(vectors.cosine(vec("Kotlin"), vec("Cricket")), 0)

    def test_positive_and_negative_examples_remain_separate(self):
        examples = [
            ({"title": "Kotlin"}, 1, 4.0),
            ({"title": "Cricket"}, -1, 4.0),
        ]
        interests = vectors.build_interest(examples, ranker._tokens, home_topics._match)
        self.assertGreater(vectors.affinity(vec("Jetpack Compose"), interests), 0)
        self.assertLess(vectors.affinity(vec("IPL"), interests), 0)
        self.assertEqual(vectors.affinity(vec("Biryani"), interests), 0)

    def test_retrieval_returns_only_approved_labels(self):
        interests = vectors.build_interest(
            [({"title": "Private name Kotlin"}, 1, 4.0)],
            ranker._tokens, home_topics._match)
        labels = vectors.retrieve_topics(home_topics.TOPICS, interests, ranker._tokens,
                                         home_topics._match)
        self.assertIn("Android development", labels)
        self.assertTrue(set(labels).issubset(home_topics.TOPICS))
        self.assertFalse(any("Private" in label for label in labels))

    def test_cold_start_and_disabled_personalization(self):
        self.assertEqual(ranker.semantic_topic_candidates({}), [])
        profile = {"personalization_strength": 0, "feedback_events": [
            {"type": "like", "title": "Kotlin", "url": "one", "surface": "home"}
        ]}
        self.assertEqual(ranker.semantic_topic_candidates(profile), [])

    def test_ranker_topic_retrieval_respects_surface(self):
        profile = {"feedback_events": [
            {"type": "like", "title": "Kotlin", "url": "one", "surface": "home"}
        ]}
        self.assertIn("Android development", ranker.semantic_topic_candidates(profile))
        self.assertEqual(ranker.semantic_topic_candidates(profile, "shorts"), [])


if __name__ == "__main__":
    unittest.main()
