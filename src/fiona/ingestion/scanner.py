"""仅读取一级目录和文件名，不打开 PDF。"""

from collections.abc import Iterator
from pathlib import Path

from .models import Paper, PaperState


def scan_pdfs(papers_dir: Path) -> Iterator[Path]:
    for domain in sorted(papers_dir.absolute().iterdir()):
        if domain.name.startswith(".") or domain.is_symlink() or not domain.is_dir():
            continue
        for path in sorted(domain.iterdir()):
            if path.suffix.lower() == ".pdf" and not path.is_symlink() and path.is_file():
                yield path


def parse_filename(filename: str) -> tuple[int, str, str]:
    parts = Path(filename).stem.split("-", 2)
    if len(parts) != 3 or not all(part.strip() for part in parts):
        raise ValueError("文件名应为 年份-来源-名称.pdf")
    year, venue, name = parts
    if len(year) != 4 or not year.isascii() or not year.isdecimal() or year.startswith("0"):
        raise ValueError("年份必须为四位整数")
    return int(year), venue, name


def build_paper(path: Path) -> Paper:
    path = path.absolute()
    year, venue, _ = parse_filename(path.name)
    domain = path.parent.name
    return Paper(
        doc_id=f"{domain}-{path.stem}",
        filename=path.name,
        file_path=str(path),
        domain=domain,
        title=None,
        authors=None,
        year=year,
        venue=venue,
        abstract=None,
        state=PaperState.UNREGISTERED,
    )
