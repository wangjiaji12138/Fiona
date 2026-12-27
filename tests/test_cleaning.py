import unittest

from fiona.cleaning.document import clean_document


def inputs(pages):
    raw = {"is_full_document": True, "pages": []}
    index = {"doc_id": "paper", "coordinates": {}, "pages": []}
    for i, entries in enumerate(pages):
        blocks = []
        locations = []
        for j, (kind, text) in enumerate(entries):
            bbox = [0, 0, 1, 1]
            blocks.append({"type": kind, "content": text, "bbox": bbox})
            locations.append({"type": kind, "block_idx": j, "section": ["A"],
                              "bbox": bbox, "needs_review": j == 0})
        raw["pages"].append({"page_idx": i, "blocks": blocks})
        index["pages"].append({"page_idx": i, "blocks": locations})
    return raw, index


class CleaningTests(unittest.TestCase):
    def test_lossless(self):
        raw, index = inputs([[("page_footnote", "  x = 2\n"), ("footer", "doi"),
                              ("header", "title"), ("page_number", "1"), ("image", ""),
                              ("code", "  x"), ("equation", "x"), ("unknown", "y")]])
        raw["pages"][0]["blocks"][4].update(image_source="images/a.jpg", captions=["Fig"])
        blocks = clean_document("paper", raw, index)["blocks"]
        self.assertEqual([b["role"] for b in blocks],
                         ["evidence"] + ["layout"] * 3 + ["evidence"] * 4)
        for j, (source, block) in enumerate(zip(raw["pages"][0]["blocks"], blocks, strict=True)):
            self.assertEqual({k: block[k] for k in source}, source)
            self.assertEqual((block["page_idx"], block["block_idx"]), (0, j))
            self.assertEqual(block["section_path"], ["A"])
            self.assertEqual(block["needs_review"], j == 0)

    def test_boundaries(self):
        data = inputs([[("doc_title", "Paper"), ("text", "Author " * 80),
                        ("text", "**Abstract—** sample"), ("text", "Keywords: graph"),
                        ("paragraph_title", "7 Acknowledgements"), ("text", "Thanks"),
                        ("paragraph_title", "References"), ("ref_text", "[1]")],
                       [("text", "continued"), ("paragraph_title", "Appendix"), ("text", "proof")]])
        roles = [b["role"] for b in clean_document("paper", *data)["blocks"]]
        self.assertEqual(roles, ["metadata"] * 2 + ["evidence"] * 2 + ["metadata"] * 5
                         + ["evidence"] * 2)

    def test_uncertain_abstract(self):
        data = inputs([[("doc_title", "Paper"), ("text", "Long paragraph " * 40)]])
        block = clean_document("paper", *data)["blocks"][1]
        self.assertEqual(block["role"], "evidence")
        self.assertTrue(block["needs_review"])

    def test_mismatch(self):
        raw, index = inputs([[("text", "a")]])
        with self.assertRaises(ValueError):
            clean_document("other", raw, index)
        index["pages"][0]["blocks"][0]["block_idx"] = 1
        with self.assertRaises(ValueError):
            clean_document("paper", raw, index)
        index["pages"][0]["blocks"].clear()
        with self.assertRaises(ValueError):
            clean_document("paper", raw, index)

    def test_download_cover(self):
        data = inputs([[("header", "PDF Download 123"), ("text", "Published")],
                       [("doc_title", "Paper"), ("text", "Authors"),
                        ("paragraph_title", "Abstract"), ("text", "Summary")]])
        roles = [b["role"] for b in clean_document("paper", *data)["blocks"]]
        self.assertEqual(roles, ["layout"] + ["metadata"] * 3 + ["evidence"] * 2)
