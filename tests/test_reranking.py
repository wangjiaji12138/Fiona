import unittest
from unittest.mock import Mock

from fiona.reranking import rerank


class RerankingTest(unittest.TestCase):
    def setUp(self):
        self.rows = [
            {
                "title": "Paper",
                "section_path": ["Paper", "Methods", "Graph"],
                "content": str(i),
                "scores": {"dense_rank": i + 1},
            }
            for i in range(5)
        ]
        self.model = Mock()

    def test_top_four_stable_and_traceable(self):
        self.model.score.return_value = [0.1, 0.5, 0.9, 0.5, 0.7]
        results = rerank("English question", self.rows, self.model)
        self.model.score.assert_called_once_with(
            "English question",
            [f"Title: Paper\nSection: Methods > Graph\nContent: {i}" for i in range(5)],
        )
        self.assertEqual([r["content"] for r in results], ["2", "4", "1", "3"])
        self.assertEqual(results[0]["scores"], {"rrf_rank": 3, "dense_rank": 3, "rerank_score": 0.9})
        self.assertNotIn("rrf_rank", self.rows[2]["scores"])

    def test_empty_and_short_results(self):
        self.assertEqual(rerank("query", [], self.model), [])
        self.model.score.assert_not_called()
        self.model.score.return_value = [0.7]
        self.assertEqual(len(rerank("query", self.rows[:1], self.model)), 1)

    def test_invalid_scores(self):
        for scores in ([float("nan")], []):
            self.model.score.return_value = scores
            with self.assertRaises(ValueError):
                rerank("query", self.rows[:1], self.model)
