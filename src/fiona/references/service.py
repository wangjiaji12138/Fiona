"""逐篇生成独立的参考文献列表、来源和复核记录。"""

import hashlib
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import NamedTemporaryFile

from fiona.ingestion.models import PaperState
from fiona.ingestion.repository import PaperRepository
from fiona.utils.config import AppConfig

from .entries import recover_gap, restore
from .grobid import check_service, parse_entry


# 调整条目边界或解析规则时递增，旧结果自动失效。
PIPELINE_VERSION = "1"


def reusable(target: Path, doc_id: str, fingerprint: str) -> bool:
    try:
        saved = json.loads(target.read_bytes())
    except (FileNotFoundError, ValueError):
        return False
    return (isinstance(saved, dict) and saved.get("doc_id") == doc_id
            and saved.get("fingerprint") == fingerprint and bool(saved.get("references"))
            and len(saved["references"]) == len(saved.get("sources", []))
            and not any("parse_failed" in r["issues"] for r in saved["reviews"]))


def build_references(document, pdf, pool):
    mode, entries = restore(document["blocks"])
    if not entries:
        raise ValueError("未识别到参考文献，请复核原文")
    ordered = []
    for entry in entries:
        if ordered and "index_gap" in entry.issues:
            recovered = recover_gap(ordered[-1], entry, pdf)
            if recovered:
                ordered.append(recovered)
        ordered.append(entry)
    titles = pool.map(parse_entry, ordered)
    refs = [{"index": e.index, "title": t} for e, t in zip(ordered, titles, strict=True)]
    reviews = [{"position": i, "issues": sorted(set(e.issues))}
               for i, e in enumerate(ordered) if e.issues]
    return {"doc_id": document["doc_id"], "index_source": mode, "references": refs,
            "sources": [e.sources for e in ordered], "reviews": reviews}


def process_references(config: AppConfig, doc_ids: list[str] | None = None, *, force=False) -> int:
    repo = PaperRepository(config.ingestion.registry_path)
    repo.load()
    papers = ([repo.get(key) for key in dict.fromkeys(doc_ids)] if doc_ids
              else repo.get_by_state(PaperState.PARSED))
    root = config.project.root / "data/processed"
    if root.resolve() != root or root.is_relative_to(config.ingestion.papers_dir):
        raise ValueError("参考文献输出路径异常")
    counts = Counter()
    failed = skipped = 0
    ready = False
    with ThreadPoolExecutor(max_workers=5) as pool:
        for paper in papers:
            folder = root / paper.doc_id
            try:
                if folder.is_symlink() or paper.state != PaperState.PARSED:
                    raise ValueError("目录或登记状态异常")
                raw = (folder / "cleaned.json").read_bytes()
                target = folder / "references.json"
                fingerprint = PIPELINE_VERSION + ":" + hashlib.sha256(raw).hexdigest()
                if not force and reusable(target, paper.doc_id, fingerprint):
                    skipped += 1
                    continue
                doc = json.loads(raw)
                if doc["doc_id"] != paper.doc_id:
                    raise ValueError("文献标识不符")
                if not ready:
                    try:
                        check_service()
                    except (OSError, ValueError) as exc:
                        print(f"GROBID 未就绪：{exc}", file=sys.stderr)
                        return 1
                    ready = True
                result = build_references(doc, Path(paper.file_path), pool)
                result["fingerprint"] = fingerprint
                issues = Counter(issue for row in result["reviews"] for issue in row["issues"])
                if issues["parse_failed"] and target.exists():
                    raise ValueError("接口解析失败，保留已有结果")
                tmp = NamedTemporaryFile(mode="w", encoding="utf-8", dir=folder, delete=False)
                try:
                    with tmp:
                        json.dump(result, tmp, ensure_ascii=False, indent=2)
                        tmp.write("\n")
                    Path(tmp.name).replace(target)
                finally:
                    Path(tmp.name).unlink(missing_ok=True)
                counts.update(issues)
                counts["references"] += len(result["references"])
                if issues["parse_failed"]:
                    raise ValueError("部分引用解析失败，已标记")
            except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
                failed += 1
                counts[type(exc).__name__] += 1
                if failed <= 3:
                    print(f"{paper.doc_id} 参考文献处理失败：{exc}", file=sys.stderr)
    print(f"成功 {len(papers)-failed-skipped} 篇，跳过 {skipped} 篇，失败 {failed} 篇，本次处理统计 {dict(counts)}")
    return 2 if failed else 0
