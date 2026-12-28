import unittest
from unittest.mock import Mock, patch

from fiona.evaluation import evaluate, metrics


def row(doc, chunk, version="v1"):
    return {"doc_id": doc, "chunk_id": chunk, "fingerprint": version}


class EvaluationTest(unittest.TestCase):
    def test_paper_and_chunk_ranks_are_independent(self):
        gold = [row("a", "1"), row("a", "2"), row("b", "3")]
        result = metrics([row("a", "0"), row("a", "2"), row("a", "2")], gold)
        self.assertEqual(result["paper"], {"hit": 1, "recall": 0.5, "first_rank": 1})
        self.assertEqual(result["chunk"], {"hit": 1, "recall": 1/3, "first_rank": 2})
        self.assertEqual(result["papers"], 1)
        self.assertIsNone(metrics([row("a", "0")], gold)["chunk"]["first_rank"])

    @patch("fiona.evaluation.hydrate", return_value=[])
    @patch("fiona.evaluation.recall")
    def test_stale_hits_keep_position_but_do_not_score(self, recall, hydrate):
        cur = Mock()
        cur.fetchall.return_value = [row("a", "1")]
        stale = {"payload": row("a", "1", "old")}
        recall.return_value = ([stale, {"payload": row("a", "1")}], [stale])
        case = {
            "question": "问题",
            "plan": {"query_en": "question", "keywords": ["term"], "filters": {}},
            "evidence": [row("a", "1")],
        }
        report = evaluate([case], cur, Mock(), Mock())
        scores = report["cases"][0]["scores"]
        self.assertEqual(scores["dense@50"]["chunk"]["first_rank"], 2)
        self.assertEqual(scores["bm25@50"]["papers"], 0)
        self.assertEqual(report["summary"]["rerank@4"]["chunk_hit"], 0)
        case["evidence"] = [row("a", "1", "old")]
        with self.assertRaises(ValueError):
            evaluate([case], cur, Mock(), Mock())
        recall.assert_called_once()
