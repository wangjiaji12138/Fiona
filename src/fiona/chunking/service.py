"""读取既有清洗和参考文献结果，逐篇提交切块结果。"""

import hashlib
import json
import sys
from collections import Counter
from pathlib import Path
from tempfile import TemporaryDirectory

from fiona.ingestion.models import PaperState
from fiona.ingestion.repository import PaperRepository
from fiona.references.service import PIPELINE_VERSION
from fiona.utils.config import AppConfig

from .document import build_document


def process_one(folder, paper, tokenizer):
    raw = (folder / "cleaned.json").read_bytes()
    cleaned = json.loads(raw)
    refs = json.loads((folder / "references.json").read_bytes())
    if cleaned["doc_id"] != paper.doc_id:
        raise ValueError("清洗文献标识不符")
    if refs["fingerprint"] != PIPELINE_VERSION + ":" + hashlib.sha256(raw).hexdigest():
        raise ValueError("参考文献与清洗结果不匹配，请先重新处理参考文献")
    metadata = paper.to_dict()
    for key in ("doc_id", "state", "file_path"):
        metadata.pop(key)
    doc = build_document(cleaned, refs, metadata, tokenizer)
    with TemporaryDirectory(dir=folder) as temp:
        target = Path(temp) / "document.json"
        with target.open("w", encoding="utf-8") as stream:
            json.dump(doc, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        target.replace(folder / "document.json")
    return doc


def chunk_papers(config: AppConfig, tokenizer, doc_ids=None, *, force=False, retry_oversized=False):
    repo = PaperRepository(config.ingestion.registry_path)
    repo.load()
    ready = {PaperState.CHUNKED, PaperState.INDEXED}
    allowed = {PaperState.PARSED, *ready}
    papers = (
        [repo.get(key) for key in dict.fromkeys(doc_ids)]
        if doc_ids
        else [p for p in repo.papers_by_id.values() if p.state in allowed]
    )
    root = config.project.root / "data/processed"
    if root.resolve() != root or root.is_relative_to(config.ingestion.papers_dir.resolve()):
        raise ValueError("切块输出路径异常")
    counts = Counter()
    failed = skipped = 0
    for paper in papers:
        folder = root / paper.doc_id
        try:
            if folder.is_symlink() or paper.state not in allowed:
                raise ValueError("目录或登记状态异常")
            target = folder / "document.json"
            if retry_oversized:
                if paper.state not in ready or not target.is_file():
                    skipped += 1
                    continue
                old = json.loads(target.read_bytes())
                if not any("oversized_object" in b.get("chunk_reviews", []) for b in old["blocks"]):
                    skipped += 1
                    continue
            elif paper.state in ready and not force and target.is_file():
                skipped += 1
                continue
            doc = process_one(folder, paper, tokenizer)
            if paper.state != PaperState.CHUNKED:
                previous = paper.state
                paper.state = PaperState.CHUNKED
                try:
                    repo.save()
                except Exception:
                    paper.state = previous
                    raise
            counts["chunks"] += len(doc["chunks"])
            for block in doc["blocks"]:
                counts.update(block.get("chunk_reviews", []))
        except (OSError, ValueError, TypeError, KeyError, AttributeError, IndexError, RuntimeError) as exc:
            failed += 1
            print(f"{paper.doc_id} 切块失败：{exc}", file=sys.stderr)
    print(
        f"成功 {len(papers) - failed - skipped} 篇，跳过 {skipped} 篇，失败 {failed} 篇，统计 {dict(counts)}"
    )
    return 2 if failed else 0
