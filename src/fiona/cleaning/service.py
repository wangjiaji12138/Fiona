"""按登记表逐篇清洗，成功后原子替换单篇中间结果。"""

import json
import sys
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

from fiona.ingestion.models import PaperState
from fiona.ingestion.repository import PaperRepository
from fiona.utils.config import AppConfig

from .document import clean_document


def clean_papers(config: AppConfig, doc_ids: list[str] | None = None) -> int:
    repo = PaperRepository(config.ingestion.registry_path)
    repo.load()
    papers = ([repo.get(key) for key in dict.fromkeys(doc_ids)] if doc_ids
              else repo.get_by_state(PaperState.PARSED))
    data = config.project.root / "data"
    root = data / "processed"
    if root.resolve() != root or root.is_relative_to(config.ingestion.papers_dir):
        raise ValueError("清洗输出路径异常")
    counts = Counter()
    failed = 0
    for paper in papers:
        key = paper.doc_id
        try:
            if paper.state != PaperState.PARSED:
                raise ValueError("仅处理 parsed 文献")
            source = data / "parsed" / key
            content = json.loads((source / "structured_content.json").read_text(encoding="utf-8"))
            index = json.loads((source / "fiona.json").read_text(encoding="utf-8"))
            result = clean_document(key, content, index)
            target = root / key
            if target.is_symlink():
                raise ValueError("输出目录不能是符号链接")
            target.mkdir(parents=True, exist_ok=True)
            tmp = NamedTemporaryFile(mode="w", encoding="utf-8", dir=target, delete=False)
            try:
                with tmp:
                    json.dump(result, tmp, ensure_ascii=False, indent=2)
                    tmp.write("\n")
                Path(tmp.name).replace(target / "cleaned.json")
            finally:
                Path(tmp.name).unlink(missing_ok=True)
            counts.update(b["role"] for b in result["blocks"])
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            failed += 1
            print(f"{key} 清洗失败：{exc}", file=sys.stderr)
    print(f"成功 {len(papers)-failed} 篇，失败 {failed} 篇，块分布 {dict(counts)}")
    return 2 if failed else 0
