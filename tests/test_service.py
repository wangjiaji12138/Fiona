import unittest
from importlib.util import find_spec
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

if not all(
    find_spec(x) for x in ("fastapi", "pymupdf", "langgraph", "openai", "pymysql")
):
    raise unittest.SkipTest("需要 viewer、workflow 和 storage 依赖")

import pymupdf
from fastapi.testclient import TestClient

from fiona.query import QueryPlanError
from fiona.service import create_app


class ServiceTests(unittest.TestCase):
    def test_query_plan_error(self):
        with (
            TestClient(create_app()) as client,
            patch("fiona.service.ask", side_effect=QueryPlanError),
        ):
            response = client.post("/ask", json={"question": "AGCRN是什么"})
            self.assertEqual(response.status_code, 422)
            self.assertIn("查询计划", response.json()["detail"])

    def test_page_and_pdf(self):
        with (
            TemporaryDirectory() as directory,
            patch("fiona.viewer.load_config") as config,
        ):
            config.return_value.ingestion.papers_dir = Path(directory)
            path = Path(directory) / "test.pdf"
            with pymupdf.open() as pdf:
                pdf.new_page()
                pdf.new_page()
                pdf.save(path)
            loc = {"page": 1, "needs_review": False, "bbox": [0.1, 0.1, 0.4, 0.5]}
            source = {
                "number": 1,
                "title": "标题",
                "year": 2025,
                "file_path": str(path),
                "section_path": ["简介"],
                "content": "<script>bad()</script>",
                "coordinates": {"unit": "normalized", "origin": "top-left"},
                "locations": [loc, dict(loc, page=2, needs_review=True)],
            }
            result = {
                "question": "你好",
                "answer": "结论[1]",
                "citations": [source],
                "status": "completed",
                "trace": [],
                "reports": {},
                "tokens_used": 9,
                "seconds": 1,
            }
            with (
                TestClient(create_app()) as client,
                patch("fiona.service.ask", return_value=result),
            ):
                self.assertEqual(client.get("/").status_code, 200)
                self.assertEqual(client.get("/pdf/unknown").status_code, 404)
                self.assertEqual(
                    client.post("/ask", json={"question": ""}).status_code, 422
                )
                response = client.post("/ask", json={"question": "你好"})
                self.assertEqual(response.status_code, 200)
                html = response.text
                self.assertIn('href="#ref-1"', html)
                self.assertNotIn("<script>bad()", html)
                self.assertEqual(html.count("<img"), 2)
                self.assertEqual(html.count("<mark"), 1)
                url = html.split('href="/pdf/')[1].split("#")[0]
                self.assertTrue(client.get("/pdf/" + url).content.startswith(b"%PDF"))
                self.assertEqual(
                    client.post("/ask?output=json", json={"question": "你好"}).json(),
                    result,
                )
