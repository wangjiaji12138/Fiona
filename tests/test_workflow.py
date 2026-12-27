"""固定模型输出测试调度路径，避免测试消耗 API 或访问论文库。"""

import json
import unittest
from importlib.util import find_spec

if not all(find_spec(x) for x in ("langgraph", "openai")):
    raise unittest.SkipTest("需要 workflow 和 deepseek 依赖")

from fiona.citations import MissingSource, cited_ids, resolve
from fiona.deepseek import ChatResult
from fiona.state import index_evidence
from fiona.workflow import ask


class Papers:
    def __init__(self, repeat=False):
        self.calls = []
        self.repeat = repeat

    def search(self, question, query, k):
        self.calls.append((question, query, k))
        doc = "paper" if self.repeat else query
        row = {
            "doc_id": doc,
            "chunk_id": doc + ":c1",
            "fingerprint": "v1",
            "content": "实验",
            "section_path": ["实验"],
            "title": doc,
            "year": 2025,
            "venue": "KDD",
            "domain": "ST",
            "chunk_type": "text",
        }
        return {"plan": {}, "results": [] if question == "empty" else [row]}

    def read(self, action, doc_id, target, offset):
        return [], [{"section_id": "s1"}]

    def locate(self, row):
        return {"locations": [{"page": 2}], "file_path": "/paper.pdf"}


class Model:
    def __init__(self, decisions=("PASS",), count=1, read_more=False, invalid=False):
        self.decisions = iter(decisions)
        self.count = count
        self.plans = 0
        self.drafts = 0
        self.read_more = read_more
        self.invalid = invalid

    def __call__(self, body, **kwargs):
        data = json.loads(body)
        if "progress" in data:
            self.plans += 1
            value = {
                "tasks": [
                    {"objective": "实验", "query": f"Q{self.plans}-{i}"}
                    for i in range(self.count)
                ]
            }
        elif "remaining_tools" in data:
            ids = list(data["evidence"])
            if self.read_more and ids:
                value = {
                    "action": "outline",
                    "doc_id": data["evidence"][ids[0]]["doc_id"],
                    "notes": [{"text": "结论", "evidence_ids": ids}],
                }
            else:
                value = {
                    "action": "finish",
                    "notes": [{"text": "结论", "evidence_ids": ids}] if ids else [],
                }
        elif "previous" in data:
            self.drafts += 1
            ids = ["unknown"] if self.invalid else list(data["evidence"])
            value = {"paragraphs": [{"text": "结论", "evidence_ids": ids}]}
        else:
            value = {"decision": next(self.decisions), "reason": "补充实验"}
        return ChatResult(json.dumps(value), "fake", 9, 1)


class WorkflowTests(unittest.TestCase):
    def test_parallel_and_local_read(self):
        model = Model(count=2, read_more=True)
        result = ask("q", Papers(), model=model)
        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["answer"], "结论[1][2]")
        self.assertEqual(len(result["reports"]), 2)
        self.assertEqual(result["tokens_used"], 70)
        self.assertEqual(model.plans, 1)

    def test_routes(self):
        for decision, plans, papers in [
            ("REVISE", 1, 1),
            ("NEED_EVIDENCE", 1, 2),
            ("REPLAN", 2, 2),
        ]:
            with self.subTest(decision=decision):
                model = Model([decision, "PASS"])
                result = ask("q", Papers(), model=model)
                self.assertEqual(result["status"], "completed")
                self.assertEqual(len(result["citations"]), papers)
                self.assertEqual((model.plans, model.drafts), (plans, 2))

    def test_limits(self):
        for question, model, options in [
            ("empty", Model(), {}),
            ("q", Model(["REVISE"]), {"revisions": 0}),
            ("q", Model(["NEED_EVIDENCE"]), {}),
            ("q", Model(), {"budget": 20}),
            ("q", Model(invalid=True), {}),
        ]:
            result = ask(question, Papers(repeat=True), model=model, **options)
            self.assertEqual(result["status"], "limited")
            self.assertIsNone(result["answer"])
            self.assertFalse(result["citations"])

    def test_changed_source_keeps_report_but_withholds_draft(self):
        class Changed(Papers):
            def locate(self, row):
                raise MissingSource("版本变化")

        result = ask("q", Changed(), model=Model())
        self.assertEqual(result["reason"], "版本变化")
        self.assertTrue(result["reports"])
        self.assertIsNone(result["answer"])

    def test_citations(self):
        lib = Papers()
        pool = index_evidence(lib.search("q", "a", 1)["results"])
        key = next(iter(pool))
        answer, citations = resolve(f"甲[{key}]乙[{key}]", pool, lib)
        self.assertEqual(answer, "甲[1]乙[1]")
        self.assertEqual(len(citations), 1)
        for fake in ("[1]", "没有来源", f"[{key}][E0000000000000000]"):
            with self.assertRaises(ValueError):
                cited_ids(fake, pool)
