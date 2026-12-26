"""扫描外部文献库并登记新增 PDF。"""

import argparse
import sys
from pathlib import Path

from fiona.ingestion.service import ingest_papers
from fiona.utils.config import DEFAULT_CONFIG, load_config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="TOML 配置路径")
    args = parser.parse_args()
    try:
        config = load_config(args.config).ingestion
        print(f"文献目录：{config.papers_dir}\n登记文件：{config.registry_path}")
        result = ingest_papers(config)
    except (OSError, ValueError, RuntimeError) as exc:
        print(f"登记失败：{exc}", file=sys.stderr)
        return 1

    print(f"发现 {result.scanned}，新增 {result.added}，已有 {result.skipped}，异常 {len(result.errors)}")
    for message in result.errors:
        print(message, file=sys.stderr)
    return 2 if result.errors else 0


if __name__ == "__main__":
    raise SystemExit(main())
