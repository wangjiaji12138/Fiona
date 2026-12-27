"""还原条目。字符位置相对于原始块，左闭右开。"""

import re
from dataclasses import dataclass, field
from pathlib import Path

HEADING = re.compile(r"(?:(?:\d+|[ivx]+)\.?\s+)?(?:references|bibliography|参考文献)[:：.]?", re.I)
NUMBER = re.compile(r"(?m)^[ \t]*(?:\[\s*(\d{1,4})\s*\]|(\d{1,3})[.)、](?=\s)|\((\d{1,3})\))")
END = re.compile(r"^(?:this article has been cited by|appendix\b|附录"
                 r"|received .{0,60}(?:revised|accepted)|\*\*.+?\*\*.{0,70}received the|acknowledg(?:e)?ments?\s*$)", re.I)


@dataclass
class Entry:
    index: int
    text: str = ""
    sources: list[dict] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)


def candidates(blocks):
    has_heading = any(b["type"] == "paragraph_title" and HEADING.fullmatch(b["content"].strip(" *"))
                      for b in blocks)
    active = False
    for b in blocks:
        kind = b["type"]
        text = b["content"].strip(" *")
        if kind in {"paragraph_title", "doc_title"}:
            if active and text.lower() == "article":
                continue
            active = bool(HEADING.fullmatch(text))
        elif (kind in {"header", "text", "ref_text"} and END.match(b["content"].strip())):
            active = False
        elif (kind == "text" and 3 <= len(text.split()) <= 15 and text.isupper()
              and not re.search(r"[0-9.,:;]", text)):
            # 未标成标题的全大写短行可能是文末声明。
            active = False
        elif kind in {"ref_text", "text"}:
            if not has_heading and kind == "ref_text":
                active = True
            if active and text and not re.match(r".*\bVol\.\s*\d+.*\bArticle \d+\.\s*Publication date:", text):
                yield b


def restore(blocks: list[dict]) -> tuple[str, list[Entry]]:
    rows = list(candidates(blocks))
    numbered = any(NUMBER.match(b["content"]) for b in rows)
    entries = []
    seen = set()
    for b in rows:
        raw = b["content"]
        markers = list(NUMBER.finditer(raw))
        starts = sorted({0, *(m.start() for m in markers)})
        for start, end in zip(starts, starts[1:] + [len(raw)]):
            part = raw[start:end].strip()
            if not part:
                continue
            marker = NUMBER.match(part)
            previous = entries[-1] if entries else None
            if marker:
                index = int(next(g for g in marker.groups() if g))
                entry = Entry(index)
                if index in seen:
                    entry.issues.append("duplicate_index")
                if index != (previous.index + 1 if previous else 1):
                    entry.issues.append("index_gap")
                seen.add(index)
                entries.append(entry)
                part = part[marker.end():].strip()
            elif previous and (numbered or not previous.text.endswith((".", "。", ")", "]", ">", "*"))
                               or re.match(r"^(?:19|20)\d\d[a-z]?\.\s", part)):
                entry = previous
                entry.issues.append("merged_boundary")
            else:
                entry = Entry(len(entries) + 1)
                if numbered:
                    entry.issues.append("missing_index")
                entries.append(entry)
            entry.sources.append({"page_idx": b["page_idx"], "block_idx": b["block_idx"],
                                  "start": start, "end": end})
            entry.text = (entry.text + " " + part).strip()
    return ("original" if numbered else "sequential"), entries


def pdf_entry(pdf: Path, page: int, index: int) -> Entry | None:
    """按同页连续方括号编号定位 PDF 文本层的条目。"""
    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError:
        return None
    try:
        with pdf.open("rb") as stream:
            text = PdfReader(stream).pages[page].extract_text()
    except (OSError, PdfReadError, IndexError, ValueError):
        return None
    match = re.search(rf"(?ms)^\[{index}\]\s+(.+?)(?=^\[{index+1}\])", text)
    if match:
        return Entry(index, " ".join(match[1].split()),
                     [{"source": "pdf_text", "page_idx": page, "start": match.start(),
                       "end": match.end()}], ["recovered_from_pdf"])
    return None


def recover_gap(previous: Entry, following: Entry, pdf: Path) -> Entry | None:
    page = following.sources[0]["page_idx"]
    if following.index != previous.index + 2 or previous.sources[-1]["page_idx"] != page:
        return None
    before = pdf_entry(pdf, page, previous.index)
    missing = pdf_entry(pdf, page, previous.index + 1)
    if (before and missing and before.sources[0]["end"] == missing.sources[0]["start"]
            and before.text.startswith(previous.text[:16])):
        return missing
    return None
