"""以 MySQL 或 JSON 持久化 doc_id 到文献的映射。"""

import json
import os
from pathlib import Path
from tempfile import NamedTemporaryFile

from .models import Paper, PaperState


class PaperRepository:
    def __init__(self, path: Path):
        self.path = path
        self.papers_by_id: dict[str, Paper] = {}

    def load(self) -> None:
        records: dict[str, Paper] = {}
        if self.path.suffix == ".cnf":
            from fiona.database import load_rows
            rows = load_rows(self.path)
            self.papers_by_id = {r["doc_id"]: Paper.from_dict(r) for r in rows}
            self.original = {r["doc_id"]: r for r in rows}
            return
        try:
            stream = self.path.open(encoding="utf-8")
        except FileNotFoundError:
            self.papers_by_id = {}
            return
        with stream:
            try:
                rows = json.load(stream)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{self.path} JSON 语法错误：{exc}") from exc
        if not isinstance(rows, list):
            raise ValueError(f"{self.path} 顶层必须是 JSON 数组")
        for number, row in enumerate(rows, 1):
            try:
                paper = Paper.from_dict(row)
                if paper.state == PaperState.UNREGISTERED:
                    raise ValueError("未登记状态仅用于扫描")
                if paper.doc_id in records:
                    raise ValueError(f"重复 doc_id {paper.doc_id}")
            except (ValueError, TypeError) as exc:
                raise ValueError(f"{self.path} 第 {number} 条记录错误：{exc}") from exc
            records[paper.doc_id] = paper
        self.papers_by_id = records

    def exists(self, doc_id: str) -> bool:
        return doc_id in self.papers_by_id

    def get(self, doc_id: str) -> Paper:
        if not self.exists(doc_id):
            raise KeyError(f"未找到登记记录：{doc_id}")
        return self.papers_by_id[doc_id]

    def get_by_state(self, state: PaperState) -> list[Paper]:
        return [p for p in self.papers_by_id.values() if p.state == state]

    def add(self, paper: Paper) -> None:
        if self.exists(paper.doc_id):
            raise ValueError(f"重复 doc_id {paper.doc_id}")
        if paper.state == PaperState.UNREGISTERED:
            raise ValueError("未登记状态不可持久化")
        self.papers_by_id[paper.doc_id] = paper

    def save(self) -> None:
        if self.path.suffix == ".cnf":
            from fiona.database import save_rows
            rows = [paper.to_dict() for paper in self.papers_by_id.values()]
            save_rows(self.path, rows, self.original)
            self.original = {r["doc_id"]: r for r in rows}
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = NamedTemporaryFile(
            mode="w", encoding="utf-8", dir=self.path.parent, delete=False
        )
        try:
            with temp:
                rows = []
                for key, paper in self.papers_by_id.items():
                    if key != paper.doc_id or paper.state == PaperState.UNREGISTERED:
                        raise ValueError(f"登记记录的键或状态无效：{key}")
                    rows.append(paper.to_dict())
                json.dump(rows, temp, ensure_ascii=False, indent=2)
                temp.write("\n")
                temp.flush()
                os.fsync(temp.fileno())
            os.replace(temp.name, self.path)
        finally:
            Path(temp.name).unlink(missing_ok=True)
