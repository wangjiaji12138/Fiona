"""对固定题集运行本地检索评估，输出 JSON 报告。"""

import argparse
import json
from pathlib import Path

from pymysql.cursors import DictCursor

from fiona.database import connect
from fiona.embedding import Encoder
from fiona.evaluation import evaluate
from fiona.reranking import Reranker
from fiona.utils.config import load_config


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cases", type=Path, default=Path("configs/retrieval_cases.json"))
    parser.add_argument("--device")
    args = parser.parse_args()
    cases = json.loads(args.cases.read_text(encoding="utf-8"))
    encoder = Encoder(device=args.device)
    ranker = Reranker(device=args.device)
    with (
        connect(load_config().ingestion.registry_path) as db,
        db.cursor(DictCursor) as cur,
    ):
        report = evaluate(cases, cur, encoder, ranker)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
