"""协调扫描、冲突检查和增量登记。"""

from collections import defaultdict
from dataclasses import dataclass, field

from fiona.utils.config import IngestionConfig

from .models import Paper, PaperState
from .repository import PaperRepository
from .scanner import build_paper, scan_pdfs


@dataclass
class IngestionResult:
    scanned: int = 0
    added: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)


def ingest_papers(config: IngestionConfig) -> IngestionResult:
    repo = PaperRepository(config.registry_path)
    repo.load()
    result = IngestionResult()
    candidates: dict[str, list[Paper]] = defaultdict(list)
    for path in scan_pdfs(config.papers_dir):
        result.scanned += 1
        try:
            paper = build_paper(path)
        except ValueError as exc:
            result.errors.append(f"{path}：{exc}")
            continue
        candidates[paper.doc_id].append(paper)

    # 先收集同一标识的所有路径，避免按遍历顺序选中冲突文件。
    for doc_id, papers in candidates.items():
        existing = repo.get(doc_id) if repo.exists(doc_id) else None
        for paper in papers:
            if existing and existing.file_path == paper.file_path:
                result.skipped += 1
            elif existing or len(papers) > 1:
                result.errors.append(f"{paper.file_path}：标识冲突 {doc_id}")
            else:
                paper.state = PaperState.REGISTERED
                repo.add(paper)
                result.added += 1

    if result.added:
        repo.save()
    return result
