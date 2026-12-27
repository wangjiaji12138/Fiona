"""仅用于常规整行或逻辑块分组失败的长对象，所有分片仍引用原字符区间。"""

import re

from .context import clip, count

# 优先语句、运算符、单元格边界。无结构的长标识符不强行切断。
BREAKS = {
    "code": (
        r"[;。]\s*|(?<=[.!?])\s+|(?=\b(?:Input|Output|Step \d+|return|else|for|while)\b)",
        r"[,，]\s*|\s+",
    ),
    "equation": (
        r"(?=\s[=+\-]\s|\\(?:sum|prod|times|cdot|pm|leq|geq)\b)|[,;]\s*",
        r"(?<=\})\s+|(?<=\d)\s+(?=\d)",
    ),
    "table": (r"</t[dh]\s*>|(?<!\\)\|", r"[,;。]\s*|\s+"),
}


def subdivide(span, tokenizer, budget):
    """按原文偏移拆分。无法安全分割时整段退回复核。"""
    pieces = []
    while count(tokenizer, span.text, True) > budget:
        head = clip(tokenizer, span.text, budget - tokenizer.num_special_tokens_to_add(pair=False))
        cut = 0
        for pattern in BREAKS[span.kind]:
            for match in re.finditer(pattern, head, re.IGNORECASE):
                if span.kind == "table" and head.rfind("<", 0, match.end()) > head.rfind(">", 0, match.end()):
                    continue
                if match.end() >= len(head) // 3 and head[: match.end()].strip():
                    cut = match.end()
            if cut:
                break
        if not cut or not span.text[cut:].strip():
            return []
        pieces.append(span.slice(0, cut))
        span = span.slice(cut)
    if span.text.strip():
        pieces.append(span)
    elif pieces:
        return []
    return pieces


def repeated_text(text):
    """长串相同词组或数字可能来自识别循环，仅提示，不改写原文。"""
    return bool(re.search(r"(\S.{0,99}?)\1{7,}", text))


def rows_with_offsets(table):
    starts = [m.start() for m in re.finditer(r"<tr\b", table.text, re.IGNORECASE)]
    if not starts:
        starts = [m.start() for m in re.finditer(r"(?m)^[ \t]*\|", table.text)]
    if not starts:
        return []
    starts[0] = 0
    ends = [*starts[1:], len(table.text)]
    return [table.slice(a, b) for a, b in zip(starts, ends, strict=True)]


def cells(row, row_index, occupied):
    """返回源字符范围与逻辑列范围；列号只用于定位，保留合并单元格。"""
    matches = list(re.finditer(r"<t[dh]\b[^>]*>.*?</t[dh]\s*>", row.text, re.IGNORECASE | re.DOTALL))
    if not matches:
        matches = list(re.finditer(r"(?<=\|)[^|\n]+", row.text))
    col = 0
    for m in matches:
        width = re.search(r"""colspan\s*=\s*['"]?(\d+)""", m[0], re.IGNORECASE)
        height = re.search(r"""rowspan\s*=\s*['"]?(\d+)""", m[0], re.IGNORECASE)
        while occupied.get(col, 0) > row_index:
            col += 1
        end = col + (int(width[1]) if width else 1)
        if height and 0 < end - col <= 4096:
            for j in range(col, end):
                occupied[j] = row_index + int(height[1])
        yield row.start + m.start(), row.start + m.end(), col, end
        col = end


def table_fragments(parts, table, tokenizer, target):
    """常规分组失败时分行、分列。完整题注、表头和数据分别只保存一次。"""
    rows = rows_with_offsets(table)
    if not rows:
        return []
    fragments = []
    for p in parts:
        if p == table:
            for i, row in enumerate(rows):
                pieces = subdivide(row, tokenizer, target)
                if not pieces:
                    return []
                for piece in pieces:
                    fragments.append((piece, i))
        else:
            if count(tokenizer, p.text, True) > target:
                return []
            fragments.append((p, None))
    # 只合并同一字段内相邻的完整行，方便对跨列片段补充行名。
    packed = []
    for p, i in fragments:
        if i is not None and p == rows[i] and packed:
            last, previous = packed[-1]
            if (
                previous is not None
                and last.start == rows[previous].start
                and count(tokenizer, last.text + p.text, True) <= target
            ):
                packed[-1] = table.slice(last.start, p.start + len(p.text)), previous
                continue
        packed.append((p, i))

    # 将原表区间映射为分片内的局部引用，动态输入无需重建整张表。
    def refs(a, b):
        for j, (p, idx) in enumerate(packed):
            if idx is None:
                continue
            lo, hi = max(a, p.start), min(b, p.start + len(p.text))
            if lo < hi:
                yield [j, lo - p.start, hi - p.start]

    title = next(([j, 0, len(p.text)] for j, (p, idx) in enumerate(packed) if idx is None), None)
    occupied = {}
    grid = [list(cells(row, i, occupied)) for i, row in enumerate(rows)]
    # 多层表头仅使用明确的跨行或 th 标记，避免将整列数据误作表头。
    depth = max(
        (int(m) for m in re.findall(r"""rowspan\s*=\s*['"]?(\d+)""", rows[0].text, re.IGNORECASE)), default=1
    )
    if depth >= len(rows) or depth > 5:
        depth = 1
    while (
        depth < len(rows)
        and re.search(r"<th\b", rows[depth].text, re.IGNORECASE)
        and not re.search(r"<td\b", rows[depth].text, re.IGNORECASE)
    ):
        depth += 1
    result = []
    for j, (p, i) in enumerate(packed):
        links = {}
        if i is not None:
            if title:
                links["caption"] = [title]
            row = rows[i]
            columns = grid[i]
            selected = [(lo, hi) for a, b, lo, hi in columns if a < p.start + len(p.text) and b > p.start]
            if i and selected:
                lo, hi = selected[0][0], selected[-1][1]
                header = [cell for level in grid[: min(i, depth)] for cell in level]
                links["header"] = [
                    ref for a, b, left, right in header if left < hi and right > lo for ref in refs(a, b)
                ]
            if columns and p.start >= columns[0][1] and len(columns) > 1:
                a, b, _, _ = columns[0]
                links["row"] = list(refs(a, min(b, p.start)))
        result.append((p, {"offset": j, "links": links}))
    return result
