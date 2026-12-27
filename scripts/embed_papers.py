"""使用本地 Qwen3-Embedding-4B 批量编码已切块的论文。"""

import argparse
import sys
from pathlib import Path

from fiona.chunking.context import MODEL
from fiona.embedding import Encoder, embed_papers
from fiona.utils.config import DEFAULT_CONFIG, load_config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--model", type=Path, default=MODEL)
    parser.add_argument("--device", help="例如 cuda:0 或 cpu")
    parser.add_argument("--batch-size", type=int, default=16)
    parser.add_argument("--doc-id", action="append")
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    if args.batch_size < 1:
        parser.error("--batch-size 必须为正数")
    try:
        return embed_papers(
            load_config(args.config),
            Encoder(args.model, args.device),
            args.doc_id,
            batch_size=args.batch_size,
            force=args.force,
        )
    except (OSError, ValueError, KeyError, RuntimeError, ImportError) as exc:
        print(f"向量化启动失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
