"""登记记录与处理状态。"""

from dataclasses import asdict, dataclass
from enum import StrEnum
from pathlib import Path


class PaperState(StrEnum):
    UNREGISTERED = "unregistered"
    REGISTERED = "registered"
    PARSED = "parsed"
    CHUNKED = "chunked"
    INDEXED = "indexed"


@dataclass
class Paper:
    doc_id: str
    filename: str
    file_path: str
    domain: str
    title: str | None
    authors: list[str] | None
    year: int
    venue: str
    abstract: str | None
    state: PaperState

    def __post_init__(self) -> None:
        for key in ("doc_id", "filename", "file_path", "domain", "venue"):
            value = getattr(self, key)
            if not isinstance(value, str) or not value.strip():
                raise ValueError(f"{key} 必须为非空字符串")
        for key in ("title", "abstract"):
            value = getattr(self, key)
            if value is not None and not isinstance(value, str):
                raise ValueError(f"{key} 必须为字符串或 null")
        if self.authors is not None and (
            not isinstance(self.authors, list)
            or any(not isinstance(name, str) or not name.strip() for name in self.authors)
        ):
            raise ValueError("authors 必须为非空姓名组成的列表或 null")
        if type(self.year) is not int or not 1000 <= self.year <= 9999:
            raise ValueError("year 必须为四位整数")
        path = Path(self.file_path)
        if not path.is_absolute() or path.name != self.filename or path.parent.name != self.domain:
            raise ValueError("file_path 必须是与 filename、domain 一致的绝对路径")
        if self.doc_id != f"{self.domain}-{path.stem}":
            raise ValueError("doc_id 与来源路径不一致")
        self.state = PaperState(self.state)

    def to_dict(self) -> dict:
        return {**asdict(self), "state": self.state.value}

    @classmethod
    def from_dict(cls, data: dict) -> "Paper":
        if not isinstance(data, dict):
            raise ValueError("每条文献记录必须是 JSON 对象")
        return cls(**data)
