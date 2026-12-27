import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fiona.references.entries import Entry, restore
from fiona.references.grobid import extract_title, parse_entry
from fiona.references.service import reusable


def block(kind, text, i, page=0):
    return {"type": kind, "content": text, "page_idx": page, "block_idx": i}


class ReferencesTests(unittest.TestCase):
    def test_pages_and_appendix(self):
        blocks = [block("text", "see [1]", 0), block("paragraph_title", "References", 1),
                  block("ref_text", "[1] Author.", 2), block("footer", "Journal", 3),
                  block("paragraph_title", "Article", 0, 1), block("text", "Title.", 1, 1),
                  block("text", "[2] Book.\n[3] Paper.", 2, 1),
                  block("paragraph_title", "Appendix", 3, 1), block("ref_text", "[4] ignored", 4, 1)]
        mode, entries = restore(blocks)
        self.assertEqual(mode, "original")
        self.assertEqual([e.text for e in entries], ["Author. Title.", "Book.", "Paper."])
        self.assertEqual([s["page_idx"] for s in entries[0].sources], [0, 1])
        self.assertEqual(entries[1].sources[0]["end"], entries[2].sources[0]["start"])

    def test_numbering(self):
        _, entries = restore([block("ref_text", s, i) for i, s in enumerate(["1. X", "3. Y", "3. Z"])])
        self.assertEqual([e.index for e in entries], [1, 3, 3])
        self.assertIn("index_gap", entries[1].issues)
        self.assertIn("duplicate_index", entries[2].issues)

    def test_author_year(self):
        mode, entries = restore([block("paragraph_title", "Bibliography", 0),
                                 block("text", "[Lee, 2020] Deep", 1),
                                 block("text", "learning.", 2),
                                 block("ref_text", "Smith. 2019. Work.", 3),
                                 block("header", "This article has been cited by:", 4),
                                 block("ref_text", "1. Other.", 5)])
        self.assertEqual(mode, "sequential")
        self.assertEqual([e.index for e in entries], [1, 2])
        self.assertEqual(entries[0].text, "[Lee, 2020] Deep learning.")

    def test_tei(self):
        xml = b'<biblStruct xmlns="urn:tei"><analytic><title>A <hi>B</hi></title></analytic></biblStruct>'
        self.assertEqual(extract_title(xml), "A B")
        self.assertEqual(extract_title(b'<b><monogr><title level="m">Book</title></monogr></b>'), "Book")
        self.assertIsNone(extract_title(b'<b><monogr><title level="j">Journal</title></monogr></b>'))

    @patch("fiona.references.grobid.LOCAL.open", side_effect=TimeoutError)
    def test_failure(self, _):
        entry = Entry(1, "Text")
        self.assertIsNone(parse_entry(entry))
        self.assertIn("parse_failed", entry.issues)

    def test_incremental(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "references.json"
            data = {"doc_id": "doc", "fingerprint": "1:abc",
                    "references": [{"index": 1, "title": None}], "sources": [[]],
                    "reviews": [{"position": 0, "issues": ["missing_title"]}]}
            path.write_text(json.dumps(data))
            self.assertTrue(reusable(path, "doc", "1:abc"))
            self.assertFalse(reusable(path, "doc", "1:def"))
            self.assertFalse(reusable(path, "doc", "2:abc"))
            data["reviews"][0]["issues"] = ["parse_failed"]
            path.write_text(json.dumps(data))
            self.assertFalse(reusable(path, "doc", "1:abc"))

    @patch("fiona.references.grobid.LOCAL.open")
    def test_missing_title(self, request):
        request.return_value.__enter__.return_value.read.return_value = b"<biblStruct/>"
        entry = Entry(1, "Unknown")
        self.assertIsNone(parse_entry(entry))
        self.assertEqual(entry.issues, ["missing_title"])
        request.assert_called_once()
