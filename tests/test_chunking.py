import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from fiona.chunking.context import MODEL, count, embedding_text, load_tokenizer, window
from fiona.chunking.document import build_document
from fiona.chunking.service import chunk_papers
from fiona.references.service import PIPELINE_VERSION
from fiona.utils.config import AppConfig, IngestionConfig, ProjectConfig


class CharTokenizer:
    def encode(self, text, add_special_tokens=True, **kw):
        return range(len(text) + int(add_special_tokens))

    def num_special_tokens_to_add(self, pair):
        return 1

    def __call__(self, text, **kw):
        return {"offset_mapping": [(i, i + 1) for i in range(len(text))]}


def block(text, kind="text", section="A", **kwargs):
    return dict(
        type=kind,
        content=text,
        section_path=["Paper", section],
        page_idx=0,
        role="evidence",
        needs_review=False,
        **kwargs,
    )


def inputs(*blocks):
    return {
        "doc_id": "test-2020-paper",
        "coordinates": {},
        "blocks": [dict(b, block_idx=i) for i, b in enumerate(blocks)],
    }


def refs():
    return {
        "doc_id": "test-2020-paper",
        "references": [{"index": 1, "title": None}],
        "index_source": "original",
    }


class ChunkTests(unittest.TestCase):
    tok = CharTokenizer()

    def make(self, *blocks):
        doc = build_document(inputs(*blocks), refs(), {}, self.tok)
        for i, chunk in enumerate(doc["chunks"]):
            self.assertNotIn("embedding_text", chunk)
            self.assertLessEqual(count(self.tok, embedding_text(doc, i, self.tok), True), 512)
        return doc

    def test_sources_and_structure(self):
        doc = self.make(
            block("top") | {"role": "layout"},
            block("A", "paragraph_title"),
            block("abc $x$"),
            block("y", "equation"),
            block("where y", "page_footnote"),
            block("last", section="B"),
        )
        first, last = doc["chunks"]
        self.assertEqual(doc["blocks"][0]["content"], "top")
        self.assertNotIn("content", doc["blocks"][2])
        self.assertEqual(first["content"], "A\nabc $x$\ny\nwhere y")
        self.assertEqual([first["content"][o["start"] : o["end"]] for o in first["objects"]], ["$x$", "y"])
        self.assertEqual(doc["sections"][last["section_id"]]["parent_id"], "s0")
        self.assertTrue(embedding_text(doc, 0, self.tok).endswith("[下一块所属章节] B"))
        self.assertTrue(embedding_text(doc, 1, self.tok).startswith("[上一块所属章节] A"))
        self.assertEqual(doc["references"], refs()["references"])

    def test_window(self):
        doc = self.make(block("a" * 80 + "$x$" + "b" * 20 + "`code`" + "c" * 5))
        c = doc["chunks"][0]
        self.assertEqual(window(self.tok, c, True), "a" * 39 + "[公式]" + "b" * 20 + "[代码]" + "c" * 5)
        self.assertEqual(window(self.tok, c, False), "a" * 64)
        self.assertEqual(embedding_text(doc, 0, self.tok), c["content"])

    def test_figures(self):
        image = block("", "image", image_source="a.webp")
        doc = self.make(image, image, block("Figure 1: plots"), block("body"), image)
        self.assertEqual(doc["chunks"][0]["content"], "Figure 1: plots")
        self.assertEqual(len(doc["chunks"][0]["source_blocks"]), 3)
        self.assertIn("missing_caption", doc["blocks"][-1]["chunk_reviews"])
        doc = self.make(image, block("Fig. 2. plots"), block("", "table"), block("end"))
        self.assertIn("image_chunks", doc["blocks"][0])
        doc = self.make(image, block("Fig. 2. plots"), image)
        self.assertIn("ambiguous_caption", doc["blocks"][0]["chunk_reviews"])

    def test_tables(self):
        for header, row in [
            ("| a |\n|---|\n", "| " + "3" * 120 + " |\n"),
            (
                '<table><tr><td rowspan="2">A</td></tr><tr><td>B</td></tr>',
                "<tr><td>" + "x" * 110 + "</td></tr>",
            ),
        ]:
            doc = self.make(block("Table 1. Data"), block(header + row * 10, "table"))
            self.assertGreater(len(doc["chunks"]), 1)
            self.assertEqual(
                "".join(c["content"] for c in doc["chunks"]), "Table 1. Data\n" + header + row * 10
            )
            for i in range(1, len(doc["chunks"])):
                self.assertIn("Table 1. Data\n" + header, embedding_text(doc, i, self.tok))

    def test_large_objects(self):
        doc = self.make(
            block("x" * 500, "equation"),
            block("where y"),
            block("z" * 600, "equation"),
            block("step\n" * 170, "code"),
            block("a\n" * 300, "equation"),
        )
        self.assertEqual(doc["blocks"][2]["content"], "z" * 600)
        self.assertIn("oversized_object", doc["blocks"][2]["chunk_reviews"])
        self.assertEqual(doc["chunks"][0]["content"], "x" * 500)
        self.assertGreater(len(doc["blocks"][3]["chunk_ranges"]), 1)
        self.assertGreater(len(doc["blocks"][4]["chunk_ranges"]), 1)

    def test_long_text(self):
        text = "A" * 200 + ". " + "B" * 700
        doc = self.make(block(text))
        self.assertEqual(doc["chunks"][0]["content"], text[:202])
        self.assertEqual("".join(c["content"] for c in doc["chunks"]), text)
        self.assertEqual(
            embedding_text(doc, 1, self.tok),
            text[138:202] + "\n" + doc["chunks"][1]["content"] + "\n" + "B" * 64,
        )

    @unittest.skipUnless((MODEL.expanduser() / "tokenizer.json").exists(), "未安装本地 Qwen Tokenizer")
    def test_local_tokenizer(self):
        self.tok = load_tokenizer()
        text = "时空预测 🌲 ASTGCN 😀 " * 220
        doc = self.make(block(text))
        self.assertEqual("".join(c["content"] for c in doc["chunks"]), text)

    def test_caption_fragments(self):
        text = "Figure 1: " + "x" * 800
        doc = self.make(
            block(
                "",
                "image",
                captions=[{"content": text, "bbox": [0, 0, 1, 1]}],
                image_source="images/test.webp",
            )
        )
        self.assertEqual("".join(c["content"] for c in doc["chunks"]), text)
        self.assertEqual(len(doc["blocks"][0]["image_chunks"]), len(doc["chunks"]))
        self.assertNotIn("content", doc["blocks"][0]["captions"][0])

    def test_oversized_row(self):
        table = "|a|\n|---|\n|" + "x" * 600 + "|"
        doc = self.make(block("before"), block(table, "table", captions=[{"content": "Table 1"}]))
        self.assertEqual(doc["blocks"][1]["content"], table)
        self.assertIn("oversized_object", doc["blocks"][1]["chunk_reviews"])

    def test_wide_table_links_and_reconstruction(self):
        header = "<tr><th>Model</th>" + "".join(f"<th>Col{i}</th>" for i in range(32)) + "</tr>"
        row = "<tr><td>STX</td>" + "".join(f"<td>{i}.12345678</td>" for i in range(32)) + "</tr>"
        raw = "<table>" + header + row + "</table>"
        doc = self.make(block(raw, "table", captions=[{"content": "Table 9 Results"}]))
        b = doc["blocks"][0]
        self.assertNotIn("chunk_reviews", b)
        self.assertEqual("".join(c["content"] for c in doc["chunks"][1:]), raw)
        last = embedding_text(doc, len(doc["chunks"]) - 1, self.tok)
        self.assertIn("Table 9 Results", last)
        self.assertIn("STX", last)
        self.assertIn("Col31", last)

    def test_single_long_cell(self):
        raw = "|task|value|\n|---|---|\n|city|" + "rainfall observation " * 100 + "|"
        doc = self.make(block(raw, "table"))
        self.assertEqual("".join(c["content"] for c in doc["chunks"]), raw)
        self.assertIn("city", embedding_text(doc, len(doc["chunks"]) - 1, self.tok))

    def test_single_line_logic(self):
        for kind, raw in [("code", "step(x); " * 160), ("equation", "x + y + " * 200 + "z")]:
            doc = self.make(block(raw, kind))
            self.assertEqual("".join(c["content"] for c in doc["chunks"]), raw)
            self.assertIn("suspected_repetition", doc["blocks"][0]["chunk_reviews"])
            self.assertNotIn("oversized_object", doc["blocks"][0]["chunk_reviews"])
            self.assertTrue(all(c["objects"][0]["type"] == kind for c in doc["chunks"]))

    def test_refine_context(self):
        doc = self.make(block("a", section="P" * 100), block("b" * 370), block("c", section="Q" * 100))
        self.assertGreater(len(doc["blocks"][1]["chunk_ranges"]), 1)
        self.assertIn("P" * 100, embedding_text(doc, 1, self.tok))
        self.assertIn("Q" * 100, embedding_text(doc, len(doc["chunks"]) - 2, self.tok))

    def test_service(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            registry = root / "papers.json"
            cfg = AppConfig(ProjectConfig(root), IngestionConfig(root / "papers", registry))
            doc = inputs(block("sample"))
            folder = root / "data/processed" / doc["doc_id"]
            folder.mkdir(parents=True)
            registry.write_text(
                json.dumps(
                    [
                        {
                            "doc_id": doc["doc_id"],
                            "filename": "2020-paper.pdf",
                            "file_path": str(root / "papers/test/2020-paper.pdf"),
                            "domain": "test",
                            "year": 2020,
                            "authors": None,
                            "abstract": None,
                            "title": None,
                            "venue": "test",
                            "state": "parsed",
                        }
                    ]
                )
            )
            raw = json.dumps(doc).encode()
            (folder / "cleaned.json").write_bytes(raw)
            (folder / "references.json").write_text(
                json.dumps(dict(refs(), fingerprint=PIPELINE_VERSION + ":" + hashlib.sha256(raw).hexdigest()))
            )
            self.assertEqual(chunk_papers(cfg, self.tok), 0)
            self.assertEqual(json.loads(registry.read_text())[0]["state"], "chunked")
            saved = (folder / "document.json").read_bytes()
            old = json.loads(saved)
            old["blocks"][0]["chunk_reviews"] = ["oversized_object"]
            (folder / "document.json").write_text(json.dumps(old))
            self.assertEqual(chunk_papers(cfg, self.tok, retry_oversized=True), 0)
            self.assertEqual((folder / "document.json").read_bytes(), saved)
            (folder / "cleaned.json").write_bytes(raw + b" ")
            self.assertEqual(chunk_papers(cfg, self.tok, retry_oversized=True), 0)
            self.assertEqual(chunk_papers(cfg, self.tok), 0)
            self.assertEqual(chunk_papers(cfg, self.tok, force=True), 2)
            self.assertEqual((folder / "document.json").read_bytes(), saved)
