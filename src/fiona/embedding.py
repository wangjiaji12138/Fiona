"""Qwen3 论文块和查询向量，按文档保存中间结果。"""

import hashlib
import json
import sys
from functools import cached_property
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import BadZipFile

import numpy as np
import torch
from torch.nn.functional import normalize

from fiona.chunking.context import LIMIT, MODEL, embedding_text, load_tokenizer

DIM = 2560
INSTRUCTION = (
    "Given a question about spatiotemporal forecasting, "
    "retrieve passages from research papers that answer it."
)


class Encoder:
    def __init__(self, path=MODEL, device=None):
        self.path = path.expanduser().resolve()
        self.device = torch.device(
            device or ("cuda" if torch.cuda.is_available() else "cpu")
        )
        self.tokenizer = load_tokenizer(self.path)
        self.tokenizer.padding_side = "left"
        # 本地权重可能就地更新，避免每次扫描数 GB 权重内容。
        files = sorted(self.path.glob("*.safetensors")) + sorted(
            self.path.glob("*.json")
        )
        self.signature = json.dumps(
            [
                "qwen3-last-l2-v1",
                str(self.path),
                [(p.name, p.stat().st_size, p.stat().st_mtime_ns) for p in files],
            ]
        )

    @cached_property
    def model(self):
        from transformers import AutoModel

        dtype = torch.float32
        if self.device.type == "cuda":
            with torch.cuda.device(self.device):
                dtype = (
                    torch.bfloat16 if torch.cuda.is_bf16_supported() else torch.float16
                )
        model = AutoModel.from_pretrained(self.path, local_files_only=True, dtype=dtype)
        if model.config.model_type != "qwen3" or model.config.hidden_size != DIM:
            raise ValueError("需要 Qwen3-Embedding-4B 模型")
        return model.to(self.device).eval()

    @torch.inference_mode()
    def encode(self, texts, *, limit=LIMIT):
        inputs = self.tokenizer(
            texts,
            padding=True,
            truncation=False,
            add_special_tokens=True,
            return_tensors="pt",
        )
        if inputs["input_ids"].shape[1] > limit:
            raise ValueError(f"输入超过 {limit} Token")
        if not inputs["attention_mask"][:, -1].all():
            raise ValueError("需要非空输入和左侧填充")
        hidden = self.model(**inputs.to(self.device), use_cache=False).last_hidden_state
        return normalize(hidden[:, -1].float(), dim=1).cpu().numpy()

    def query(self, question):
        if not question.strip():
            raise ValueError("问题不能为空")
        return self.encode(
            [f"Instruct: {INSTRUCTION}\nQuery: {question}"],
            limit=self.model.config.max_position_embeddings,
        )[0]


def valid_vectors(vectors, size):
    return (
        vectors.shape == (size, DIM)
        and vectors.dtype == np.float32
        and np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-5)
    )


def embed_document(folder, encoder, batch_size, force=False):
    if batch_size < 1:
        raise ValueError("批大小必须为正数")
    raw = (folder / "document.json").read_bytes()
    doc = json.loads(raw)
    chunks = doc["chunks"]
    ids = [chunk["chunk_id"] for chunk in chunks]
    if doc["doc_id"] != folder.name or any(c["doc_id"] != folder.name for c in chunks):
        raise ValueError("文献标识不一致")
    if (
        not ids
        or len(set(ids)) != len(ids)
        or not all(isinstance(i, str) and i for i in ids)
    ):
        raise ValueError("证据块标识为空或重复")
    fingerprint = hashlib.sha256(raw + encoder.signature.encode()).hexdigest()
    target = folder / "embeddings.npz"
    if not force and target.is_file():
        try:
            with np.load(target, allow_pickle=False) as saved:
                if (
                    saved["fingerprint"].item() == fingerprint
                    and saved["chunk_ids"].tolist() == ids
                    and valid_vectors(saved["vectors"], len(ids))
                ):
                    return 0
        except (BadZipFile, ValueError, KeyError, EOFError, OSError):
            pass

    batches = []
    for start in range(0, len(ids), batch_size):
        texts = [
            embedding_text(doc, i, encoder.tokenizer)
            for i in range(start, min(start + batch_size, len(ids)))
        ]
        batches.append(encoder.encode(texts))
    vectors = np.concatenate(batches)
    if not valid_vectors(vectors, len(ids)):
        raise ValueError("向量形状、类型或范数异常")
    with TemporaryDirectory(dir=folder) as tmp:
        path = Path(tmp) / target.name
        np.savez(
            path,
            chunk_ids=ids,
            vectors=vectors,
            fingerprint=fingerprint,
            doc_id=folder.name,
            model=encoder.signature,
        )
        path.replace(target)
    return len(ids)


def embed_papers(config, encoder, doc_ids=None, *, batch_size=16, force=False):
    from fiona.ingestion.models import PaperState
    from fiona.ingestion.repository import PaperRepository

    repo = PaperRepository(config.ingestion.registry_path)
    repo.load()
    papers = (
        [repo.get(key) for key in dict.fromkeys(doc_ids)]
        if doc_ids
        else [p for p in repo.papers_by_id.values() if p.state == PaperState.CHUNKED or (force and p.state == PaperState.INDEXED)]
    )
    root = config.project.root / "data/processed"
    if root.resolve() != root or root.is_relative_to(
        config.ingestion.papers_dir.resolve()
    ):
        raise ValueError("向量输出目录异常")
    failed = skipped = total = 0
    for paper in papers:
        folder = root / paper.doc_id
        try:
            if (
                folder.resolve() != folder
                or folder.parent != root
                or paper.state not in (PaperState.CHUNKED, PaperState.INDEXED)
            ):
                raise ValueError("目录或登记状态异常")
            size = embed_document(folder, encoder, batch_size, force)
            if size and paper.state == PaperState.INDEXED:
                paper.state = PaperState.CHUNKED
                repo.save()
            total += size
            skipped += int(size == 0)
        except (
            OSError,
            ValueError,
            KeyError,
            IndexError,
            TypeError,
            RuntimeError,
        ) as exc:
            print(f"{paper.doc_id} 向量化失败：{exc}", file=sys.stderr)
            failed += 1
    print(
        f"成功 {len(papers) - failed - skipped} 篇，跳过 {skipped} 篇，失败 {failed} 篇，共生成 {total} 条向量"
    )
    return 2 if failed else 0
