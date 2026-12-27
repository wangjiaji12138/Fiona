import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

try:
    import numpy as np
    import torch
except ImportError as exc:
    raise unittest.SkipTest("需要 embedding 可选依赖") from exc

from fiona.embedding import DIM, Encoder, embed_document


class EmbeddingTests(unittest.TestCase):
    def test_query(self):
        enc = Encoder.__new__(Encoder)
        enc.model = SimpleNamespace(
            config=SimpleNamespace(max_position_embeddings=40960)
        )
        enc.encode = Mock(return_value=np.ones((1, DIM)))
        self.assertEqual(enc.query("如何预测交通流？").shape, (DIM,))
        text = enc.encode.call_args.args[0][0]
        self.assertTrue(text.startswith("Instruct: "))
        self.assertTrue(text.endswith("\nQuery: 如何预测交通流？"))
        with self.assertRaises(ValueError):
            enc.query(" ")

    def test_pooling_and_limit(self):
        class Inputs(dict):
            def to(self, device):
                return self

        enc = Encoder.__new__(Encoder)
        enc.device = "cpu"
        inputs = Inputs(
            input_ids=torch.tensor([[0, 2], [1, 2]]),
            attention_mask=torch.tensor([[0, 1], [1, 1]]),
        )
        enc.tokenizer = Mock(return_value=inputs)
        hidden = torch.tensor([[[0.0, 0.0], [3.0, 4.0]], [[1.0, 0.0], [0.0, 2.0]]])
        enc.model = Mock(return_value=SimpleNamespace(last_hidden_state=hidden))
        np.testing.assert_allclose(enc.encode(["a", "ab"]), [[0.6, 0.8], [0, 1]])
        with self.assertRaises(ValueError):
            enc.encode(["a", "ab"], limit=1)

    def test_document(self):
        class Tokenizer:
            def encode(self, text, **kwargs):
                return list(text)

            def __call__(self, text, **kwargs):
                return {"offset_mapping": [(i, i + 1) for i in range(len(text))]}

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            chunks = [
                {
                    "chunk_id": str(i),
                    "doc_id": folder.name,
                    "section_id": "s",
                    "objects": [],
                    "content": str(i),
                }
                for i in range(3)
            ]
            source = folder / "document.json"
            doc = {"doc_id": folder.name, "chunks": chunks}
            source.write_text(json.dumps(doc))
            enc = SimpleNamespace(
                tokenizer=Tokenizer(),
                signature="test",
                encode=Mock(
                    side_effect=lambda texts: np.eye(len(texts), DIM, dtype=np.float32)
                ),
            )
            self.assertEqual(embed_document(folder, enc, 2), 3)
            self.assertEqual(enc.encode.call_args_list[0].args[0], ["0\n1", "0\n1\n2"])
            self.assertEqual(embed_document(folder, enc, 2), 0)
            target = folder / "embeddings.npz"
            with np.load(target) as result:
                self.assertEqual(result["chunk_ids"].tolist(), ["0", "1", "2"])
                self.assertEqual(result["vectors"].shape, (3, DIM))
            old = target.read_bytes()
            chunks[1]["content"] = "changed"
            source.write_text(json.dumps(doc))
            enc.encode.side_effect = lambda texts: np.zeros(
                (len(texts), DIM), dtype=np.float32
            )
            with self.assertRaises(ValueError):
                embed_document(folder, enc, 2)
            self.assertEqual(old, target.read_bytes())
