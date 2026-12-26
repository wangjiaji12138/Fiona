"""按登记顺序处理 PDF，每篇独立提交。"""

import json
import sys
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory

from fiona.ingestion.models import PaperState
from fiona.ingestion.repository import PaperRepository
from fiona.utils.config import AppConfig

from .document import build_index, pdf_rotations
from .mineru import parse


def parse_papers(config: AppConfig, doc_ids: list[str] | None = None) -> int:
    repo = PaperRepository(config.ingestion.registry_path)
    repo.load()
    root = config.project.root / "data/parsed"
    if root.resolve().is_relative_to(config.ingestion.papers_dir):
        raise ValueError("解析目录不能位于原始文献库内")
    selected = [repo.get(key) for key in dict.fromkeys(doc_ids)] if doc_ids else list(repo.papers_by_id.values())
    root.mkdir(parents=True, exist_ok=True)
    failed = done = skipped = 0
    for paper in selected:
        if paper.state != PaperState.REGISTERED:
            skipped += 1
            continue
        key = paper.doc_id
        target = root / key
        stage = "读取"
        print(f"MinerU | {key}", flush=True)
        try:
            path = Path(paper.file_path)
            if target.exists() or target.is_symlink():
                raise FileExistsError(f"请检查已有产物 {target}，未覆盖")
            before = path.stat()
            rotations = pdf_rotations(path)
            with TemporaryDirectory(dir=root) as tmp:
                out = Path(tmp) / "result"
                (out / "images").mkdir(parents=True)
                stage = "解析"
                count = parse(path, out)
                stage = "校验"
                after = path.stat()
                if count != len(rotations) or (before.st_ino, before.st_mtime_ns) != (after.st_ino, after.st_mtime_ns):
                    raise ValueError("解析期间原文件发生变化或页数不符")
                index = build_index(out, key, rotations)
                stage = "写入"
                repo.load()
                current = repo.get(key)
                if current.state != PaperState.REGISTERED or current.file_path != paper.file_path:
                    raise ValueError("登记状态或来源路径发生变化")
                updates = {}
                conflicts = {}
                for field, value in index["metadata"].items():
                    original = getattr(current, field)
                    if original is None:
                        updates[field] = value
                    elif value and value != original:
                        conflicts[field] = {"registered": original, "extracted": value}
                index["conflicts"] = conflicts
                (out / "fiona.json").write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n",
                                                encoding="utf-8")
                repo.papers_by_id[key] = replace(current, **updates, state=PaperState.PARSED)
                out.rename(target)
                try:
                    repo.save()
                except Exception:
                    target.rename(out)
                    raise
                done += 1
                print(f"完成 {count} 页，冲突 {len(conflicts)} 项 | {target}", flush=True)
        except Exception as exc:
            failed += 1
            message = f"MinerU | {key} | {stage}失败 | {type(exc).__name__}: {exc}"
            print(message, file=sys.stderr)
            try:
                with (root / "errors.log").open("a", encoding="utf-8") as log:
                    print(message, file=log)
            except OSError as error:
                print(f"写入错误日志失败：{error}", file=sys.stderr)
    print(f"成功 {done}，跳过 {skipped}，失败 {failed}")
    return 2 if failed else 0
