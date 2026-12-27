"""将研究问题转换为英文查询和关键词，输出混合检索候选证据。"""

import argparse
import json

from fiona.embedding import Encoder
from fiona.query import Translator
from fiona.retrieval import search


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--device", help="例如 cuda:0 或 cpu")
    parser.add_argument("--limit", type=int, default=50, help="每路召回数量")
    parser.add_argument("--top-k", type=int, default=20, help="融合后返回数量")
    args = parser.parse_args()
    if not args.question.strip() or min(args.limit, args.top_k) < 1:
        parser.error("问题不能为空，数量必须为正数")
    result = search(
        args.question,
        Translator(device=args.device),
        Encoder(device=args.device),
        limit=args.limit,
        top_k=args.top_k,
    )
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
