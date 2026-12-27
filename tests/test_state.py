import unittest
from importlib.util import find_spec

from fiona.state import (
    GlobalState,
    ResearchState,
    index_evidence,
    initial_state,
    merge_records,
    research_update,
)

ROW = {
    "doc_id": "P",
    "chunk_id": "P:c1",
    "fingerprint": "v1",
    "content": "原文",
    "section_path": ["方法"],
    "title": "论文",
    "year": 2025,
    "venue": "KDD",
    "domain": "ST",
    "chunk_type": "text",
    "scores": {"rrf_rank": 1},
}


def branch(task_id, round_id=1):
    evidence = index_evidence([{**ROW, "scores": {"rrf_rank": round_id}}])
    return ResearchState(
        question="如何构图？",
        task={
            "task_id": task_id,
            "objective": "核对公式",
            "round_id": round_id,
            "token_budget": 100,
        },
        queries=["graph"],
        candidates=[ROW],
        evidence=evidence,
        notes=[{"text": "笔记", "evidence_ids": list(evidence)}],
        gaps=[],
        tokens_used=10,
    )


class StateTests(unittest.TestCase):
    def test_identity(self):
        pool = index_evidence(
            [ROW, {**ROW, "scores": {}}, {**ROW, "fingerprint": "v2"}]
        )
        self.assertEqual(len(pool), 2)
        self.assertTrue(all("scores" not in row for row in pool.values()))
        with self.assertRaises(ValueError):
            index_evidence([ROW, {**ROW, "content": "冲突"}])

    def test_merge(self):
        a = research_update(branch("A"))["reports"]
        self.assertEqual(merge_records(a, a), a)
        b = research_update(branch("A", 2))["reports"]
        self.assertEqual(set(merge_records(a, b)), {"A:1", "A:2"})
        self.assertEqual(len(a), 1)
        with self.assertRaises(ValueError):
            merge_records(a, {"A:1": {**a["A:1"], "tokens_used": 50}})

    def test_unresolved_source(self):
        state = branch("A")
        state["notes"][0]["evidence_ids"] = ["unknown"]
        with self.assertRaises(ValueError):
            research_update(state)

    @unittest.skipUnless(find_spec("langgraph"), "需要 workflow 可选依赖")
    def test_parallel_graph(self):
        from langgraph.graph import END, START, StateGraph
        from langgraph.types import Send

        graph = StateGraph(GlobalState)
        graph.add_conditional_edges(
            START,
            lambda _: [Send("research", branch("A")), Send("research", branch("B"))],
        )
        graph.add_node("research", research_update, input_schema=ResearchState)
        graph.add_edge("research", END)
        app = graph.compile()
        result = app.invoke(initial_state("如何构图？", token_budget=500))
        self.assertEqual(set(result["reports"]), {"A:1", "B:1"})
        self.assertEqual(len(result["evidence"]), 1)
        self.assertNotIn("queries", result)
        self.assertNotIn("candidates", result)
        for report in result["reports"].values():
            self.assertEqual(
                report["notes"][0]["evidence_ids"], list(result["evidence"])
            )
