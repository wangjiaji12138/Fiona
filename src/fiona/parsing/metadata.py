"""从首页提取有明确依据的题名、署名和原文摘要。"""

import re


def split_authors(values: list[str]) -> list[str] | None:
    names = []
    for value in values:
        value = re.sub(r"<sup>.*?</sup>", " ", value).replace("**", "")
        value = re.sub(r"(?<=[^\W\d_])\d+(?:,\d+)*", "", value)
        for part in re.split(r"[,;，、]|\s+and\s+", value):
            name = part.strip(" *∗†‡\t\n")
            if not name:
                continue
            if (not re.fullmatch(r"[^\W\d_][^\d_@,:;(){}<>/]*", name)
                    or not (2 <= len(name.split()) <= 6 or re.fullmatch(r"[\u3400-\u9fff]{2,6}", name))
                    or re.search(r"\b(university|school|institute|department|anonymous|et al)\b", name, re.I)):
                return None
            names.append(name)
    return names or None


def extract_metadata(content: dict) -> dict:
    properties = content["metadata"].get("document") or {}
    blocks = content["pages"][0]["blocks"]
    title_idx = next((i for i, b in enumerate(blocks) if b["type"] == "doc_title"), None)
    title = blocks[title_idx]["content"].strip() if title_idx is not None else ""
    authors = split_authors(properties.get("authors") or [])
    start = 0 if title_idx is None else title_idx + 1
    abstract = []
    for i in range(start, len(blocks)):
        block = blocks[i]
        if block["type"] not in ("text", "paragraph_title"):
            continue
        match = re.match(r"^(?:abstract\b|摘\s*要)(?:\s*[:：—–.-]\s*|\s+|$)(.*)",
                         block["content"].replace("**", "").strip(), re.I | re.S)
        if not match:
            continue
        if not authors and title_idx is not None:
            byline = [b["content"] for b in blocks[start:i] if b["type"] == "text"]
            bold = [name for line in byline for name in re.findall(r"\*\*(.+?)\*\*", line)]
            authors = split_authors(bold or byline)
        if match[1]:
            abstract.append(match[1])
        for following in blocks[i + 1:]:
            if following["type"] in ("page_number", "header", "footer", "page_footnote", "aside_text"):
                continue
            if following["type"] != "text":
                break
            text = re.split(r"(?im)^\s*\**(?:key\s*words|index terms|关键词|(?:1\.?\s+)?introduction)\b",
                            following["content"], maxsplit=1)
            if text[0].strip():
                abstract.append(text[0].strip())
            if len(text) > 1:
                break
        break
    return {"title": title or properties.get("title") or None, "authors": authors,
            "abstract": "\n\n".join(abstract) or None}
