import json
import unittest
from importlib.util import find_spec
from unittest.mock import Mock, patch

from fiona.query import PLAN_SCHEMA, QueryPlanError, Translator, parse_plan
from fiona.retrieval import fuse, hydrate, recall


def plan():
    return {
        "query_en": "Which models use adaptive graphs?",
        "keywords": ["adaptive graph", "AGCRN"],
        "filters": {"year": {"gt": 2023}, "venue": "KDD"},
    }


class RetrievalTest(unittest.TestCase):
    def test_exact_year_requires_exact_filter(self):
        question = "2025 年的 AST-DGCN 如何构图？"
        with self.assertRaises(ValueError):
            parse_plan(json.dumps(dict(plan(), filters={"year": {"gte": 2025}})), question)
        raw = json.dumps(dict(plan(), filters={"year": 2025}))
        self.assertEqual(parse_plan(raw, question)["filters"], {"year": 2025})

    def test_bad_output_never_falls_back(self):
        translate = Translator.__new__(Translator)
        translate.generate = Mock(return_value="invalid")
        with self.assertRaises(QueryPlanError):
            translate("中文问题")
        self.assertEqual(translate.generate.call_count, 2)

    @unittest.skipUnless(find_spec("xgrammar"), "需要 embedding 依赖")
    def test_query_grammar(self):
        import xgrammar as xgr

        compiler = xgr.GrammarCompiler(xgr.TokenizerInfo([]))
        grammar = compiler.compile_json_schema(
            PLAN_SCHEMA, any_whitespace=False, separators=(",", ":")
        )

        def accepts(raw):
            matcher = xgr.GrammarMatcher(grammar, terminate_without_stop_token=True)
            return matcher.accept_string(raw) and matcher.is_terminated()

        raw = '{"query_en":"What is AGCRN","keywords":["AGCRN"],"filters":{}}'
        self.assertTrue(accepts(raw))
        self.assertFalse(accepts(raw.replace('"filters":', '"filters:')))
        self.assertFalse(accepts(raw.replace('["AGCRN"]', '[]')))
        self.assertFalse(accepts(raw.replace('{}', '{"sql":"x"}')))
        self.assertTrue(accepts(json.dumps(plan(), separators=(",", ":"))))

    def test_invalid_filters(self):
        for filters in [
            {"year": True},
            {"year": {"gt": 2025, "lte": 2024}},
            {"venue": "AAAI"},
            {"sql": "x"},
        ]:
            with self.assertRaises(ValueError):
                parse_plan(json.dumps(dict(plan(), filters=filters)), "KDD")

    @patch("fiona.retrieval.qdrant", return_value=[{"points": []}, {"points": []}])
    def test_keyword_only_and_filters(self, api):
        encoder = Mock()
        encoder.query.return_value.tolist.return_value = [0.5]
        recall(plan(), encoder, 50)
        encoder.query.assert_called_once_with(plan()["query_en"])
        dense, sparse = api.call_args.args[2]["searches"]
        self.assertEqual(
            sparse["query"], {"text": "adaptive graph AGCRN", "model": "qdrant/bm25"}
        )
        self.assertEqual(dense["filter"], sparse["filter"])
        self.assertEqual(
            dense["filter"]["must"],
            [
                {"key": "year", "range": {"gt": 2023}},
                {"key": "venue", "match": {"value": "KDD"}},
            ],
        )

    def test_rrf_and_stale_fingerprint(self):
        def point(chunk):
            return {
                "payload": {"doc_id": "p", "chunk_id": chunk, "fingerprint": "current"}
            }

        ranked = fuse([point("a"), point("b")], [point("b"), point("c")])
        self.assertEqual(ranked[0][0][1], "b")
        self.assertAlmostEqual(ranked[0][1]["rrf_score"], 1 / 62 + 1 / 61)
        cursor = Mock()
        cursor.fetchall.return_value = [
            dict(point("b")["payload"], fingerprint="old"),
            dict(point("a")["payload"], section_path='["Methods"]'),
        ]
        (row,) = hydrate(cursor, ranked, "model", 1)
        self.assertEqual(row["section_path"], ["Methods"])
        self.assertEqual(row["chunk_id"], "a")
