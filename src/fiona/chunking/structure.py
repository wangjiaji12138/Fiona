"""章节树、图表关联及原文切片。"""

import re
from dataclasses import dataclass, replace

VISUAL = {"image", "chart", "table"}
CAPTION = re.compile(r"^\s*[*_]*(fig(?:ure)?\.?|table|图|表)\s*(?:[A-Z]?\d+|[IVX]+|[A-Z][.:])", re.IGNORECASE)
INLINE = re.compile(
    r"(?<!\\)\$\$.*?(?<!\\)\$\$|(?<!\\)\$[^$\n]+?(?<!\\)\$|"
    r"\\\(.*?\\\)|\\\[.*?\\\]|\x60[^\n\x60]+\x60",
    re.DOTALL,
)


@dataclass(frozen=True)
class Span:
    block: int
    field: str
    text: str
    kind: str = "text"
    start: int = 0

    def slice(self, start, end=None):
        return replace(self, text=self.text[start:end], start=self.start + start)


def sections(blocks):
    tree = {}
    active = []
    for block in blocks:
        path = block.pop("section_path") or [""]
        common = 0
        for sid, name in zip(active, path):
            if tree[sid]["name"] != name:
                break
            common += 1
        if block["type"] in {"paragraph_title", "doc_title"} and common == len(path):
            common -= 1
        active = active[:common]
        for i in range(common, len(path)):
            sid = f"s{len(tree)}"
            tree[sid] = {
                "section_id": sid,
                "name": path[i],
                "section_path": path[: i + 1] if any(path) else [],
                "parent_id": active[-1] if active else None,
            }
            active.append(sid)
        block["section_id"] = active[-1]
        block["chunk_ranges"] = []
    return tree


def review(block, reason):
    block["needs_review"] = True
    block.setdefault("chunk_reviews", []).append(reason)


def groups(blocks):
    """先识别无内置题注的连续子图，再双向检查题注唯一性。"""
    runs = []
    claims = {}
    for i, block in enumerate(blocks):
        if block["role"] != "evidence":
            continue
        kind = block["type"]
        if (
            kind in {"image", "chart"}
            and runs
            and runs[-1][-1] == i - 1
            and blocks[i - 1]["type"] in {"image", "chart"}
            and block["section_id"] == blocks[i - 1]["section_id"]
            and not blocks[i - 1].get("captions")
        ):
            runs[-1].append(i)
        else:
            runs.append([i])
    candidates = {}
    for j, run in enumerate(runs):
        first = blocks[run[0]]
        if first["type"] not in VISUAL or any(blocks[i].get("captions") for i in run):
            continue
        options = []
        for i in (run[0] - 1, run[-1] + 1):
            if not 0 <= i < len(blocks):
                continue
            b = blocks[i]
            if (
                b["section_id"] != first["section_id"]
                or b["role"] != "evidence"
                or b["type"] not in {"text", "caption", "image_caption", "table_caption"}
            ):
                continue
            m = CAPTION.match(b["content"])
            if m and (m[1].lower() in {"table", "表"}) == (first["type"] == "table"):
                options.append(i)
                claims.setdefault(i, []).append(j)
        candidates[j] = options
    taken = set()
    for j, options in candidates.items():
        if len(options) == 1 and len(claims[options[0]]) == 1:
            runs[j].append(options[0])
            runs[j].sort()
            taken.add(options[0])
        else:
            for i in runs[j]:
                review(blocks[i], "ambiguous_caption" if options else "missing_caption")
    for run in runs:
        if len(run) > 1 or run[0] not in taken:
            yield run


def spans(blocks, run):
    for i in run:
        b = blocks[i]
        for key in ("captions", "content", "footnotes"):
            if key != "content":
                for j, item in enumerate(b.get(key, [])):
                    if item["content"].strip():
                        yield Span(i, f"{key}.{j}.content", item["content"])
                continue
            text = b["content"]
            if not text.strip():
                continue
            if b["type"] in {"equation", "code", "table"}:
                yield Span(i, key, text, b["type"])
                continue
            start = 0
            for match in INLINE.finditer(text):
                if start < match.start():
                    yield Span(i, key, text[start : match.start()], start=start)
                yield Span(
                    i, key, match[0], "code" if match[0].startswith(chr(96)) else "equation", match.start()
                )
                start = match.end()
            if start < len(text):
                yield Span(i, key, text[start:], start=start)
