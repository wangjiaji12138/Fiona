"""从本地清洗结果及参考文献生成可溯源的论文证据块。"""

import argparse
import sys
from pathlib import Path

from fiona.chunking.context import MODEL, load_tokenizer
from fiona.chunking.service import chunk_papers
from fiona.utils.config import DEFAULT_CONFIG, load_config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--doc-id", action="append", help="仅处理指定论文，可重复指定")
    parser.add_argument("--tokenizer", type=Path, default=MODEL, help="本地 Qwen3-Embedding-4B 目录")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--retry-oversized", action="store_true", help="仅重算已有超限标记的论文")
    mode.add_argument("--force", action="store_true", help="同时重算已切块论文")
    args = parser.parse_args()
    try:
        config = load_config(args.config)
        tokenizer = load_tokenizer(args.tokenizer)
        return chunk_papers(
            config, tokenizer, args.doc_id, force=args.force, retry_oversized=args.retry_oversized
        )
    except (ImportError, OSError, ValueError, KeyError, RuntimeError) as exc:
        print(f"切块启动失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
