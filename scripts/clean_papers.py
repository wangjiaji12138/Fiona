"""清洗已解析的论文并保留原始块定位。"""

import argparse
import sys
from pathlib import Path

from fiona.cleaning.service import clean_papers
from fiona.utils.config import DEFAULT_CONFIG, load_config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--doc-id", action="append", help="只处理指定文献，可重复指定")
    args = parser.parse_args()
    try:
        return clean_papers(load_config(args.config), args.doc_id)
    except (OSError, ValueError, KeyError) as exc:
        print(f"清洗启动失败：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
