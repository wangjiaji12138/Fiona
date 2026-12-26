import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fiona.ingestion.models import Paper, PaperState
from fiona.ingestion.repository import PaperRepository
from fiona.parsing.metadata import extract_metadata
from fiona.parsing.service import parse_papers
from fiona.utils.config import AppConfig, IngestionConfig, ProjectConfig


def export(path, out):
    blocks = [
        {"type": "doc_title", "content": "Title", "level": 1},
        {"type": "text", "content": "**A. Smith**∗ Lab a@lab.org"},
        {"type": "paragraph_title", "content": "Abstract", "level": 2},
        {"type": "text", "content": "Part one."},
        {"type": "text", "content": "Part two."},
        {"type": "paragraph_title", "content": "Introduction", "level": 2},
        {"type": "image", "content": "", "image_source": "images/a.png"},
        {"type": "page_number", "content": "91"},
    ]
    doc = {
        "metadata": {"producer": {"name": "mineru", "version": "4.5.4"}},
        "extensions": {"docvortex_layout": {"pages": [
            {"page_idx": 0, "width_pt": 612, "height_pt": 792}]}},
        "pages": [{"page_idx": 0, "blocks": blocks}], "is_full_document": True,
    }
    (out / "document.md").write_text("Title")
    (out / "images/a.png").write_bytes(b"image")
    for name in ("document.json", "structured_content.json"):
        (out / name).write_text(json.dumps(doc))
    return 1


class ParsingTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.output = root / "data/parsed"
        self.config = AppConfig(ProjectConfig(root), IngestionConfig(root / "library", root / "papers.json"))
        self.repo = PaperRepository(root / "papers.json")
        for key in ("A", "B"):
            path = root / "library" / "X" / f"{key}.pdf"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
            self.repo.add(Paper(f"X-{key}", path.name, str(path), "X", "Original", None,
                                2020, "Test", None, PaperState.REGISTERED))
        self.repo.save()
        self.enterContext(patch("fiona.parsing.service.pdf_rotations", return_value=[0]))
        self.parser = self.enterContext(patch("fiona.parsing.service.parse", side_effect=export))

    def test_commit_index_and_skip(self):
        self.assertEqual(parse_papers(self.config, ["X-A"]), 0)
        self.repo.load()
        paper = self.repo.get("X-A")
        self.assertEqual(paper.state, PaperState.PARSED)
        self.assertEqual(paper.title, "Original")
        self.assertEqual(paper.authors, ["A. Smith"])
        self.assertEqual(paper.abstract, "Part one.\n\nPart two.")
        index = json.loads((self.output / "X-A/fiona.json").read_text())
        self.assertEqual(index["conflicts"]["title"]["extracted"], "Title")
        page = index["pages"][0]
        self.assertEqual((page["page_number"], page["printed_numbers"]), (1, ["91"]))
        self.assertEqual(page["blocks"][6]["section"], ["Title", "Introduction"])
        self.assertTrue(page["blocks"][6]["needs_review"])
        self.assertEqual(parse_papers(self.config, ["X-A"]), 0)
        self.parser.assert_called_once()

    def test_invalid_export_continue_and_retry(self):
        def missing_image(path, out):
            count = export(path, out)
            if path.stem == "A":
                (out / "images/a.png").unlink()
            return count

        self.parser.side_effect = missing_image
        self.assertEqual(parse_papers(self.config), 2)
        self.repo.load()
        self.assertEqual(self.repo.get("X-A").state, PaperState.REGISTERED)
        self.assertEqual(self.repo.get("X-B").state, PaperState.PARSED)
        self.assertFalse((self.output / "X-A").exists())
        self.assertIn("X-A", (self.output / "errors.log").read_text())
        self.parser.side_effect = export
        self.assertEqual(parse_papers(self.config), 0)
        self.assertEqual(self.parser.call_count, 3)

    def test_save_failure_rolls_back(self):
        with patch.object(PaperRepository, "save", side_effect=OSError("disk full")):
            self.assertEqual(parse_papers(self.config, ["X-A"]), 2)
        self.repo.load()
        self.assertEqual(self.repo.get("X-A").state, PaperState.REGISTERED)
        self.assertFalse((self.output / "X-A").exists())

    def test_metadata(self):
        doc = {"metadata": {"document": {"authors": ["A Smith1,2, B Jones3 and C Li4*"]}},
               "pages": [{"blocks": []}]}
        self.assertEqual(extract_metadata(doc), {"authors": ["A Smith", "B Jones", "C Li"],
                                                 "title": None, "abstract": None})
