"""可核对的 PDF 结构候选：保留文字、坐标与检测限制，不推断实验语义。"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
import re
from typing import Any, BinaryIO, Iterator

import pymupdf

from fiona.parsing.pdf import PdfExtractionError, PdfPage, _normalize, _open_document

STRUCTURE_VERSION = 2

_CAPTION = re.compile(r"^(Table|Figure|Fig\.)\s*\d+[A-Za-z]?\s*[:.]\s+", re.I)
_NUMBERED_HEADING = re.compile(r"^(\d+(?:\.\d+)*)(?:\.)?\s+[A-Za-z]")
_NAMED_HEADING = re.compile(
    r"^(abstract|introduction|conclusions?|references|acknowledg(?:e)?ments?|"
    r"appendix(?:\s+[A-Z])?|related work|experiments|methods|preliminaries)$", re.I,
)


@dataclass(frozen=True, slots=True)
class StructuredPdfPage(PdfPage):
    """与基础页面共用物理页号；结构字段均为未经人工确认的候选。"""

    rotation: int = 0
    layout: str = "single_column"
    blocks: list[dict[str, Any]] = field(default_factory=list)
    tables: list[dict[str, Any]] = field(default_factory=list)
    images: list[dict[str, Any]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def _bbox(values: Any) -> list[float]:
    return [round(float(value), 3) for value in values]


def _union(boxes: list[list[float]]) -> list[float]:
    return [min(b[0] for b in boxes), min(b[1] for b in boxes),
            max(b[2] for b in boxes), max(b[3] for b in boxes)]


def _lines(page: pymupdf.Page) -> tuple[list[dict[str, Any]], float]:
    # 图片只保存位置，避免把原始图片字节写入 JSONL 或大量占用内存。
    raw = page.get_text("dict", flags=pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES)
    lines = []
    sizes: Counter[float] = Counter()
    prose_sizes: Counter[float] = Counter()
    for block_index, block in enumerate(raw["blocks"]):
        if block["type"] != 0:
            continue
        for line in block["lines"]:
            spans = line["spans"]
            text = _normalize("".join(span["text"] for span in spans))
            if not text:
                continue
            weights: Counter[float] = Counter()
            fonts: Counter[str] = Counter()
            for span in spans:
                weight = len(span["text"].strip())
                size = round(span["size"], 1)
                weights[size] += weight
                fonts[span["font"]] += weight
                sizes[size] += weight
                if (weight >= 40 and sum(c.isalpha() for c in span["text"]) > weight * .6
                        and not span["flags"] & 16 and abs(line["dir"][1]) < .1):
                    prose_sizes[size] += weight
            size = weights.most_common(1)[0][0] if weights else 0
            lines.append({
                "text": text, "bbox": _bbox(line["bbox"]), "size": size,
                "font": fonts.most_common(1)[0][0],
                "bold": sum(len(s["text"].strip()) for s in spans if s["flags"] & 16)
                >= max(1, sum(len(s["text"].strip()) for s in spans)) * .8,
                "direction": list(line["dir"]), "source_block": block_index,
                "math": any("math" in s["font"].lower() or "cmmi" in s["font"].lower()
                            or any(c in s["text"] for c in "∑∈∏√⊤") for s in spans),
            })
    # 结果表常占满一页，不能让表格小字号成为正文基准。
    body_sizes = prose_sizes or sizes
    body_size = body_sizes.most_common(1)[0][0] if body_sizes else 10.0
    joined = []
    for line in lines:
        previous = joined[-1] if joined else None
        # ACM / NeurIPS 的章节编号和标题常被 PDF 保存为两个同行 line。
        if (previous and re.fullmatch(r"\d+(?:\.\d+)*\.?", previous["text"])
                and previous["bold"] and line["bold"]
                and previous["source_block"] == line["source_block"]
                and abs(previous["bbox"][1] - line["bbox"][1]) < 2
                and 0 <= line["bbox"][0] - previous["bbox"][2] < 30
                and line["size"] >= body_size * .98):
            previous["text"] += " " + line["text"]
            previous["bbox"] = _union([previous["bbox"], line["bbox"]])
        else:
            joined.append(line)
    return joined, body_size


def _gutter(lines: list[dict[str, Any]], width: float) -> float | None:
    """只在页面中部确有左右长行及共同纵向范围时启用双栏。"""
    long_lines = [l for l in lines if l["bbox"][2] - l["bbox"][0] >= width * .25
                  and abs(l["direction"][1]) < .1]
    left = [l["bbox"] for l in long_lines if l["bbox"][2] < width * .52]
    right = [l["bbox"] for l in long_lines if l["bbox"][0] > width * .48]
    if len(left) < 3 or len(right) < 3:
        return None
    end, start = max(b[2] for b in left), min(b[0] for b in right)
    overlap = min(max(b[3] for b in left), max(b[3] for b in right)) - max(
        min(b[1] for b in left), min(b[1] for b in right))
    if start - end < width * .015 or overlap < 30:
        return None
    return (end + start) / 2


def _kind(line: dict[str, Any], body_size: float, page_number: int,
          width: float, height: float) -> tuple[str, int | None]:
    text, box = line["text"], line["bbox"]
    if abs(line["direction"][1]) > .1 or box[2] < width * .07 or box[0] > width * .93:
        return "marginal", None
    if box[3] < height * .04 or box[1] > height * .95:
        return "marginal", None
    if _CAPTION.match(text):
        return "caption", None
    if (page_number == 1 and line["size"] >= body_size * 1.3 and box[1] < height * .22
            and (line["bold"] or line["size"] >= body_size * 1.6)):
        return "title", None
    short = (len(text) <= 100 and len(text.split()) <= 14
             and sum(c.isalpha() for c in text) >= 3
             and not text.endswith((".", ",", ";", ":", "-"))
             and not text.startswith(("•", "(")))
    named = _NAMED_HEADING.fullmatch(text)
    numbered = _NUMBERED_HEADING.match(text)
    styled = line["bold"] and line["size"] >= body_size * (.98 if numbered else 1.05)
    if short and (named or (styled and not any(c in text for c in "=∈@"))):
        if numbered:
            return "heading", min(6, numbered.group(1).count(".") + 1)
        return "heading", 1 if named or line["size"] >= body_size * 1.15 else 2
    return "paragraph", None


def _blocks(lines: list[dict[str, Any]], body_size: float, page_number: int,
            width: float, height: float, gutter: float | None) -> list[dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    # 首个已知正文标题之前的作者、单位等保留为文字，不写入章节路径。
    frontmatter_end = min((l["bbox"][1] for l in lines if _NAMED_HEADING.fullmatch(l["text"])), default=0)
    for line in lines:
        kind, level = _kind(line, body_size, page_number, width, height)
        box = line["bbox"]
        if page_number == 1 and kind == "heading" and box[1] < frontmatter_end:
            kind, level = "paragraph", None
        column = 0 if gutter is None or box[2] <= gutter else 1 if box[0] >= gutter else -1
        previous = groups[-1] if groups else None
        # 同一 PDF 原生块可能同时包含章节标题和正文，必须先按行拆开。
        # 图注后续行沿用同块图注类别；标题先逐行保留，排序后单独判断合并。
        if (previous and previous["source_block"] == line["source_block"]
                and previous["column"] == column
                and (previous["type"] == kind == "paragraph"
                     or previous["type"] == "caption" and kind == "paragraph")):
            previous["text"] += "\n" + line["text"]
            previous["bbox"] = _union([previous["bbox"], box])
            previous["lines"].append({"text": line["text"], "bbox": box})
        else:
            groups.append({"type": kind, "text": line["text"], "bbox": box,
                           "heading_level": level, "source_block": line["source_block"],
                           "_style": (line["font"], line["size"], line["bold"]),
                           "column": column, "lines": [{"text": line["text"], "bbox": box}]})
    return groups


def _reading_order(blocks: list[dict[str, Any]], gutter: float | None,
                   tables: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if gutter is None:
        return sorted(blocks, key=lambda b: (b["bbox"][1], b["bbox"][0]))
    # 已检测的通栏表作为整体分带，避免左栏正文插入表格的左右半部之间。
    blocks = list(blocks)
    for table in tables:
        box = table["bbox"]
        if not box[0] < gutter < box[2]:
            continue
        members = [b for b in blocks if "members" not in b
                   and b["bbox"][0] >= box[0] - 2 and b["bbox"][2] <= box[2] + 2
                   and b["bbox"][1] >= box[1] - 2 and b["bbox"][3] <= box[3] + 2]
        if members:
            blocks = [b for b in blocks if b not in members]
            blocks.append({"bbox": box, "column": -1,
                           "members": sorted(members, key=lambda b: (b["bbox"][1], b["bbox"][0]))})
    # 通栏标题/图注作为纵向分带边界，每带先左栏后右栏。
    ordered = []
    remaining = [b for b in blocks if b["column"] != -1]
    for spanning in sorted((b for b in blocks if b["column"] == -1), key=lambda b: b["bbox"][1]):
        before = [b for b in remaining if b["bbox"][1] < spanning["bbox"][1]]
        ordered.extend(sorted(before, key=lambda b: (b["column"], b["bbox"][1], b["bbox"][0])))
        remaining = [b for b in remaining if b["bbox"][1] >= spanning["bbox"][1]]
        ordered.append(spanning)
    ordered.extend(sorted(remaining, key=lambda b: (b["column"], b["bbox"][1], b["bbox"][0])))
    return [member for block in ordered for member in block.get("members", [block])]


def _heading_continues(previous: dict[str, Any], current: dict[str, Any]) -> bool:
    """以样式和几何关系判断下一块是否为同一标题的续行。"""
    if (previous["type"] != "heading" or current["type"] != "heading"
            or previous["column"] != current["column"]
            or previous["heading_level"] != current["heading_level"]):
        return False
    # 明确的新章节标记优先于距离；不把两个紧邻的独立章节拼在一起。
    if (_NUMBERED_HEADING.match(current["text"])
            or _NAMED_HEADING.fullmatch(current["text"])
            or _NAMED_HEADING.fullmatch(previous["text"])
            or previous["text"].endswith((".", ":", ";", "?", "!"))):
        return False
    font, size, bold = previous["_style"]
    next_font, next_size, next_bold = current["_style"]
    if font != next_font or bold != next_bold or abs(size - next_size) > .3:
        return False
    # 使用字号作为尺度，避免同一个绝对距离对大标题和小标题含义不同。
    before, after = previous["lines"][-1]["bbox"], current["lines"][0]["bbox"]
    gap = after[1] - before[3]
    left_difference = abs(before[0] - after[0])
    center_difference = abs((before[0] + before[2]) / 2 - (after[0] + after[2]) / 2)
    # 字体的字形外框可能轻微重叠；仍要求第二行整体向下，排除同行碎片。
    return (after[1] > before[1] and after[3] > before[3]
            and -size * .25 <= gap <= size * .6
            and min(left_difference, center_difference) <= size * .5)


def _merge_heading_blocks(blocks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """在编号和章节继承之前合并标题，保留每条原始行的位置。"""
    merged: list[dict[str, Any]] = []
    for block in blocks:
        if merged and _heading_continues(merged[-1], block):
            previous = merged[-1]
            previous["text"] += " " + block["text"]
            previous["bbox"] = _union([previous["bbox"], block["bbox"]])
            previous["lines"].extend(block["lines"])
        else:
            merged.append(block)
    return merged


def _tables(page: pymupdf.Page, strategy: str) -> list[dict[str, Any]]:
    tables = []
    finder = page.find_tables(strategy=strategy)
    for index, table in enumerate(finder.tables, 1):
        if table.row_count < 2 or table.col_count < 2:
            continue
        rows = [[_normalize(cell) if cell is not None else None for cell in row]
                for row in table.extract()]
        tables.append({
            "table_id": f"p{page.number + 1:04d}_t{index:03d}", "bbox": _bbox(table.bbox),
            "rows": rows, "row_count": table.row_count, "column_count": table.col_count,
            "cell_bboxes": [[_bbox(cell) if cell is not None else None for cell in row.cells]
                            for row in table.rows],
            "header": {"names": table.header.names, "external": table.header.external,
                       "bbox": _bbox(table.header.bbox) if table.header.bbox else None},
            "caption_block_id": None, "block_ids": [], "needs_review": True,
        })
    return tables


def _link_tables(tables: list[dict[str, Any]], blocks: list[dict[str, Any]]) -> None:
    for table in tables:
        box = table["bbox"]
        for block in blocks:
            if any(box[0] <= (line["bbox"][0] + line["bbox"][2]) / 2 <= box[2]
                   and box[1] <= (line["bbox"][1] + line["bbox"][3]) / 2 <= box[3]
                   for line in block["lines"]):
                table["block_ids"].append(block["block_id"])
        candidates = []
        for block in blocks:
            if block["type"] != "caption" or not block["text"].lower().startswith("table"):
                continue
            b = block["bbox"]
            distance = max(box[1] - b[3], b[1] - box[3], 0)
            if distance <= 80 and min(box[2], b[2]) > max(box[0], b[0]):
                candidates.append((distance, block["block_id"]))
        if candidates:
            table["caption_block_id"] = min(candidates)[1]


def iter_structured_pages(
    source: str | Path | bytes | BinaryIO, *, table_strategy: str = "lines",
) -> Iterator[StructuredPdfPage]:
    """逐页流式解析；表格/图片检测失败保留正文并告警，文字失败中止文件。"""
    if table_strategy not in {"lines", "lines_strict", "text"}:
        raise ValueError(f"Unsupported table strategy: {table_strategy}")
    doc = _open_document(source)
    section_path: list[str] = []
    try:
        if doc.needs_pass:
            raise PdfExtractionError("PDF is password-protected; decrypt it before extraction")
        for index in range(doc.page_count):
            try:
                page = doc.load_page(index)
                # 提取坐标为未旋转坐标，尺寸也统一到这一坐标系。
                width, height = float(page.cropbox.width), float(page.cropbox.height)
                lines, body_size = _lines(page)
                gutter = _gutter(lines, width)
                warnings = ["structure_heuristic_review_required"]
                if page.rotation:
                    warnings.append("rotated_page_review_required")
                if any(line["math"] for line in lines):
                    warnings.append("formula_text_not_reconstructed")
                try:
                    tables = _tables(page, table_strategy)
                except Exception as exc:
                    tables = []
                    warnings.append(f"table_detection_failed: {type(exc).__name__}: {exc}")
                blocks = _reading_order(_blocks(lines, body_size, index + 1, width, height, gutter), gutter, tables)
                blocks = _merge_heading_blocks(blocks)
                for order, block in enumerate(blocks, 1):
                    block["block_id"] = f"p{index + 1:04d}_b{order:04d}"
                    block["order"] = order
                    if block["type"] == "heading":
                        level = block["heading_level"]
                        section_path = section_path[:level - 1] + [block["text"]]
                    block["section_path"] = list(section_path)
                    block["section_title"] = section_path[-1] if section_path else None
                    del block["source_block"]
                    del block["_style"]
                _link_tables(tables, blocks)
                if tables:
                    warnings.append("table_structure_review_required")
                if table_strategy == "text":
                    warnings.append("text_table_strategy_may_misidentify_prose")
                linked = {t["caption_block_id"] for t in tables}
                if any(b["type"] == "caption" and b["text"].lower().startswith("table")
                       and b["block_id"] not in linked for b in blocks):
                    warnings.append("table_caption_without_detected_table")
                if any(b["type"] == "caption" and not b["text"].lower().startswith("table") for b in blocks):
                    warnings.append("figure_content_not_interpreted")
                try:
                    images = [{"image_id": f"p{index + 1:04d}_i{i:03d}", "bbox": _bbox(info["bbox"]),
                               "width": info["width"], "height": info["height"]}
                              for i, info in enumerate(page.get_image_info(), 1)]
                except Exception as exc:
                    images = []
                    warnings.append(f"image_detection_failed: {type(exc).__name__}: {exc}")
                text = "\n\n".join(b["text"] for b in blocks)
                if not text:
                    warnings.append("no_text_extracted_ocr_may_be_needed")
                if images:
                    warnings.append("image_content_not_ocr_processed")
                if "\ufffd" in text:
                    warnings.append("replacement_characters_in_text")
                result = StructuredPdfPage(index + 1, text, width, height, page.rotation,
                                           "two_column" if gutter is not None else "single_column",
                                           blocks, tables, images, warnings)
            except Exception as exc:
                raise PdfExtractionError(f"Could not extract PDF page {index + 1}: {exc}") from exc
            yield result
    finally:
        doc.close()
