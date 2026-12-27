"""用本地 Qwen3-Reranker-4B 比较英文问题与论文证据。"""

from functools import cached_property
from math import isfinite

import torch

from fiona.embedding import INSTRUCTION
from fiona.models import RERANKER_MODEL

PREFIX = (
    "<|im_start|>system\nJudge whether the Document meets the requirements based on "
    'the Query and the Instruct provided. Note that the answer can only be "yes" or "no".'
    "<|im_end|>\n<|im_start|>user\n"
)
SUFFIX = "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"


def document(row):
    title = row["title"] or row["doc_id"]
    path = list(row["section_path"])
    if path and path[0] == title:
        path = path[1:]
    return f"Title: {title}\nSection: {' > '.join(path)}\nContent: {row['content']}"


class Reranker:
    def __init__(self, device=None, batch_size=4, path=RERANKER_MODEL):
        if batch_size < 1:
            raise ValueError("精排批大小必须为正数")
        self.batch_size = batch_size
        self.device = torch.device(device or ("cuda" if torch.cuda.is_available() else "cpu"))
        self.path = path

    @cached_property
    def tokenizer(self):
        from transformers import AutoTokenizer

        return AutoTokenizer.from_pretrained(self.path, local_files_only=True, padding_side="left")

    @cached_property
    def model(self):
        from transformers import AutoModelForCausalLM

        model = AutoModelForCausalLM.from_pretrained(
            self.path, local_files_only=True,
            dtype="auto" if self.device.type == "cuda" else torch.float32,
        )
        return model.to(self.device).eval()

    @torch.inference_mode()
    def score(self, query, documents):
        tokenizer = self.tokenizer
        prefix = tokenizer.encode(PREFIX, add_special_tokens=False)
        suffix = tokenizer.encode(SUFFIX, add_special_tokens=False)
        label_ids = tokenizer.convert_tokens_to_ids(["no", "yes"])
        header = f"<Instruct>: {INSTRUCTION}\n<Query>: {query}\n<Document>: "
        budget = self.model.config.max_position_embeddings - len(prefix) - len(suffix)
        scores = []
        for start in range(0, len(documents), self.batch_size):
            texts = [header + doc for doc in documents[start:start + self.batch_size]]
            pairs = tokenizer(texts, add_special_tokens=False, truncation=False)["input_ids"]
            if any(len(pair) > budget for pair in pairs):
                raise ValueError("问题与证据合计超出精排模型上下文长度")
            inputs = tokenizer.pad(
                {"input_ids": [prefix + pair + suffix for pair in pairs]},
                padding=True, return_attention_mask=True, return_tensors="pt",
            ).to(self.device)
            logits = self.model(**inputs, use_cache=False, logits_to_keep=1).logits
            scores.extend(logits[:, -1, label_ids].float().softmax(dim=-1)[:, 1].tolist())
        return scores


def rerank(query, candidates, ranker, k=4):
    if k < 1:
        raise ValueError("精排返回数量必须为正数")
    if not candidates:
        return []
    scores = ranker.score(query, [document(row) for row in candidates])
    ranked = []
    for rank, (row, score) in enumerate(zip(candidates, scores, strict=True), 1):
        if not isfinite(score):
            raise ValueError("精排分数无效")
        details = {**row["scores"], "rrf_rank": rank, "rerank_score": score}
        ranked.append({**row, "scores": details})
    return sorted(ranked, key=lambda row: -row["scores"]["rerank_score"])[:k]
