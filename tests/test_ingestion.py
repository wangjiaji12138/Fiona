import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from fiona.ingestion.models import PaperState
from fiona.ingestion.repository import PaperRepository
from fiona.ingestion.scanner import parse_filename
from fiona.ingestion.service import ingest_papers
from fiona.utils.config import IngestionConfig, load_config

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/ingest_papers.py"


class IngestionTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.library = self.root / "papers"
        self.library.mkdir()
        self.settings = self.root / "configs/settings.toml"
        self.settings.parent.mkdir()
        self.settings.write_text(
            '[project]\nroot = ".."\n[ingestion]\npapers_dir = "papers"\n'
            'registry_path = "data/papers.json"\n', encoding="utf-8"
        )
        self.config = load_config(self.settings).ingestion
        self.registry = self.root / "data/papers.json"
        self.pdf = self.create("Traditional-ST/2019-AAAI-ASTGCN.pdf")
        self.key = "Traditional-ST-2019-AAAI-ASTGCN"

    def create(self, name):
        path = self.library / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
        return path

    def cli(self):
        return subprocess.run(
            [sys.executable, str(SCRIPT), "--config", str(self.settings)],
            cwd=self.root, capture_output=True, text=True,
        )

    def test_cli_incremental(self):
        first = self.cli()
        self.assertEqual(first.returncode, 0, first.stderr)
        self.assertIn("新增 1", first.stdout)
        before = self.registry.read_bytes()
        record, = json.loads(before)
        self.assertEqual(before.decode(), json.dumps([record], ensure_ascii=False, indent=2) + "\n")
        self.assertEqual(record, dict(
            doc_id=self.key, filename=self.pdf.name, file_path=str(self.pdf),
            domain="Traditional-ST", year=2019, venue="AAAI", state="registered",
            title=None, authors=None, abstract=None,
        ))
        self.pdf.write_bytes(b"annotation")
        with patch.object(PaperRepository, "save", side_effect=AssertionError):
            self.assertEqual(ingest_papers(self.config).skipped, 1)
        self.assertEqual(before, self.registry.read_bytes())
        self.assertEqual(self.pdf.read_bytes(), b"annotation")

    def test_mapping_and_state(self):
        ingest_papers(self.config)
        repo = PaperRepository(self.registry)
        repo.load()
        paper = repo.get(self.key)
        paper.title = "测试标题"
        paper.authors = ["李明", "王华"]
        paper.abstract = "测试摘要"
        paper.state = PaperState.PARSED
        repo.save()
        self.create("ST-LLM/2025-KDD-X-Y.pdf")
        result = ingest_papers(self.config)
        self.assertEqual((result.added, result.skipped), (1, 1))
        repo.load()
        self.assertEqual(repo.get_by_state(PaperState.PARSED), [paper])
        self.assertEqual(repo.get("ST-LLM-2025-KDD-X-Y").domain, "ST-LLM")
        with self.assertRaises(KeyError):
            repo.get("missing")

    def test_scan_scope_and_errors(self):
        self.assertEqual(parse_filename("2025-KDD-A-B.pdf"), (2025, "KDD", "A-B"))
        for name in ("2020-A-B.pdf", ".hidden/2020-A-B.pdf", "X/Y/2020-A-B.pdf",
                     "X/notes.txt", "X/202A-B-C.pdf", "X/2020--C.pdf", "X/2020-B-.pdf"):
            self.create(name)
        result = self.cli()
        self.assertEqual(result.returncode, 2)
        self.assertIn("发现 4，新增 1，已有 0，异常 3", result.stdout)
        self.assertEqual(len(json.loads(self.registry.read_text())), 1)

    def test_collision(self):
        other = self.create("Traditional-ST/2019-AAAI-ASTGCN.PDF")
        self.assertEqual(len(ingest_papers(self.config).errors), 2)
        self.assertFalse(self.registry.exists())
        other.unlink()
        ingest_papers(self.config)
        before = self.registry.read_bytes()
        other.touch()
        result = ingest_papers(self.config)
        self.assertEqual((result.skipped, len(result.errors)), (1, 1))
        self.assertEqual(self.registry.read_bytes(), before)

    def test_corrupt_registry(self):
        ingest_papers(self.config)
        original = self.registry.read_bytes()
        self.create("Other/2024-A-B.pdf")
        rows = json.loads(original)
        for bad, error in [
            ("{broken", "语法错误"),
            ("{}", "JSON 数组"),
            (json.dumps(rows * 2), "重复 doc_id"),
            (json.dumps(rows + [{}]), "第 2 条记录"),
        ]:
            with self.subTest(error=error):
                self.registry.write_text(bad)
                with self.assertRaisesRegex(ValueError, error):
                    ingest_papers(self.config)
                self.assertEqual(self.registry.read_text(), bad)

    def test_write_failure(self):
        ingest_papers(self.config)
        original = self.registry.read_bytes()
        self.create("Other/2024-A-B.pdf")
        with patch("fiona.ingestion.repository.os.replace", side_effect=OSError):
            with self.assertRaises(OSError):
                ingest_papers(self.config)
        self.assertEqual(self.registry.read_bytes(), original)
        self.assertEqual(list(self.registry.parent.iterdir()), [self.registry])

    def test_configuration(self):
        self.assertEqual(self.config, IngestionConfig(self.library, self.registry))
        with self.assertRaises(ValueError):
            IngestionConfig(self.library, self.library / "data.json")
        self.settings.write_text('[project]\nroot = ".."\n')
        self.assertEqual(self.cli().returncode, 1)
        self.assertFalse(self.registry.exists())
