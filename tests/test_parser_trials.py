import tempfile
import unittest
from pathlib import Path

from fiona.parsing.trial import check_export


class TrialExportTests(unittest.TestCase):
    def test_portable_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "document.json").write_text('{"pages": [{}]}')
            md = out / "document.md"
            image = out / "images/fig.png"
            image.parent.mkdir()
            image.touch()
            md.write_text(f"![figure]({image})")
            with self.assertRaisesRegex(ValueError, "临时目录"):
                check_export(out, 1)
            md.write_text("![figure](images/fig.png)")
            check_export(out, 1)
            image.unlink()
            with self.assertRaisesRegex(ValueError, "图片"):
                check_export(out, 1)

    def test_incomplete_page_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp)
            (out / "document.json").write_text('{"pages": {"1": {}}}')
            (out / "document.md").write_text("Test")
            with self.assertRaisesRegex(ValueError, "页数"):
                check_export(out, 2)
