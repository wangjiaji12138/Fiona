"""Fiona 的本地模型入口，允许目录链接到共享权重。"""

from pathlib import Path

MODEL_DIR = Path(__file__).resolve().parents[2] / "models"
EMBEDDING_MODEL = MODEL_DIR / "Qwen3-Embedding-4B"
QUERY_MODEL = MODEL_DIR / "Qwen3-8B"
RERANKER_MODEL = MODEL_DIR / "Qwen3-Reranker-4B"
