"""还原文末参考文献并调用本地 GROBID 提取题名。"""

import argparse
import sys
from pathlib import Path

from fiona.references.service import process_references
from fiona.utils.config import DEFAULT_CONFIG, load_config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--doc-id", action="append", help="只处理指定文献，可重复指定")
    parser.add_argument("--force", action="store_true", help="强制重算选中文献")
    args = parser.parse_args()
    try:
        return process_references(load_config(args.config), args.doc_id, force=args.force)
    except (OSError, ValueError, KeyError) as exc:
        print(f"参考文献处理启动失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
