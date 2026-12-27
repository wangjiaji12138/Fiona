"""按章节组织切片，生成双向原文映射。"""

import itertools
import re
from copy import deepcopy

from .context import LIMIT, WINDOW, clip, count, embedding_text
from .oversized import repeated_text, subdivide, table_fragments
from .structure import VISUAL, groups, review, sections, spans

TARGET = LIMIT - 2 * WINDOW - 8


def join(parts):
    text = ""
    sources = []
    previous = None
    for span in parts:
        key = (span.block, span.field)
        if previous and key != previous:
            text += "\n"
        start = len(text)
        text += span.text
        sources.append((span, start, len(text)))
        previous = key
    return text, sources


def split_text(span, tokenizer, target):
    while count(tokenizer, span.text, True) > target:
        head = clip(tokenizer, span.text, target - tokenizer.num_special_tokens_to_add(pair=False))
        if not head.strip():
            break
        cut = len(head)
        for pattern in (r"\n\s*\n", r"(?<=[.!?])\s+|[。！？]"):
            boundaries = [m.end() for m in re.finditer(pattern, head) if head[: m.end()].strip()]
            if boundaries:
                cut = boundaries[-1]
                break
        if not span.text[cut:].strip():
            break
        yield span.slice(0, cut)
        span = span.slice(cut)
    yield span


def table_rows(span):
    text = span.text
    rows = list(re.finditer(r"<tr\b[^>]*>.*?</tr\s*>", text, re.IGNORECASE | re.DOTALL))
    if rows:
        headers = 1
        for i, row in enumerate(rows):
            if i >= headers and (
                not re.search(r"<th\b", row[0], re.IGNORECASE) or re.search(r"<td\b", row[0], re.IGNORECASE)
            ):
                break
            sizes = re.findall(r"""rowspan\s*=\s*['"]?(\d+)""", row[0], re.IGNORECASE)
            headers = max(headers, i + max(map(int, sizes), default=1))
        cuts = [r.start() for r in rows[headers:]]
    else:
        lines = list(re.finditer(r"(?m)^[^\n]*\S[^\n]*$", text))
        if len(lines) < 2 or "|" not in lines[0][0]:
            return []
        headers = 2 if re.fullmatch(r"[\s|:-]+", lines[1][0]) else 1
        cuts = [line.start() for line in lines[headers:]]
    points = [0, *cuts, len(text)]
    return [span.slice(a, b) for a, b in itertools.pairwise(points)] if cuts else []


def pack_rows(prefix, rows, tokenizer):
    """整行分组。任一行连同固定前缀超限时保留整个对象待复核。"""
    result = []
    current = []
    for row in rows:
        if count(tokenizer, join(prefix + current + [row])[0], True) > LIMIT:
            if not current or count(tokenizer, join(prefix + [row])[0], True) > LIMIT:
                return []
            result.append(current)
            current = []
        current.append(row)
    if current:
        result.append(current)
    return result


def partition(parts, tokenizer, target):
    """先保留完整对象，再按可用的逻辑边界拆分。"""
    groups_out = []
    current = []
    for part in parts:
        if part.kind == "text":
            pieces = split_text(part, tokenizer, target)
        elif count(tokenizer, part.text, True) <= LIMIT:
            pieces = [part]
        else:
            if part.kind == "equation":
                pattern = r"\\\\(?:\[[^\]]*\])?\s*|\n+"
            elif part.kind == "code":
                pattern = r"\n(?=\s*(?:def |class |function |Step |\d+[.:]|\n))"
            else:
                return []
            ends = [m.end() for m in re.finditer(pattern, part.text)]
            points = [0, *ends, len(part.text)]
            pieces = [part.slice(a, b) for a, b in itertools.pairwise(points) if b > a]
            if part.kind == "code" and any(count(tokenizer, p.text, True) > LIMIT for p in pieces):
                pieces = []
                start = 0
                for line in part.text.splitlines(keepends=True):
                    pieces.append(part.slice(start, start + len(line)))
                    start += len(line)
        expanded = []
        for piece in pieces:
            if count(tokenizer, piece.text, True) > LIMIT:
                if piece.kind not in {"code", "equation"}:
                    return []
                fragments = subdivide(piece, tokenizer, target)
                if not fragments:
                    return []
                expanded.extend(fragments)
            else:
                expanded.append(piece)
        for piece in expanded:
            if (
                current
                and piece.text.strip()
                and join(current)[0].strip()
                and count(tokenizer, join(current + [piece])[0], True) > target
            ):
                groups_out.append(current)
                current = []
            current.append(piece)
    if current:
        groups_out.append(current)
    return groups_out


def build_document(cleaned, refs, metadata, tokenizer):
    if refs["doc_id"] != cleaned["doc_id"]:
        raise ValueError("参考文献标识不符")
    doc = deepcopy(cleaned)
    blocks = doc["blocks"]
    doc.update(
        metadata=metadata,
        references=refs["references"],
        index_source=refs["index_source"],
        sections=sections(blocks),
        chunks=[],
    )
    plans = []
    chunks = doc["chunks"]

    def plan(parts, run, kind, shared=None):
        plans.append((list(parts), run, kind, shared))

    def emit(parts, run, kind, shared=None):
        text, offsets = join(parts)
        if not text.strip() or count(tokenizer, text, True) > LIMIT:
            raise ValueError("空块或正文超限")
        cid = f"{doc['doc_id']}:c{len(chunks)}"
        chunk = {
            "chunk_id": cid,
            "doc_id": doc["doc_id"],
            "section_id": blocks[run[0]]["section_id"],
            "chunk_type": kind,
            "content": text,
            "source_blocks": [],
            "objects": [],
        }
        if shared:
            if "links" in shared:
                chunk["table_fragment"] = shared
            else:
                chunk["shared_prefix"] = shared
        for span, start, end in offsets:
            b = blocks[span.block]
            mapping = {
                "field": span.field,
                "start": span.start,
                "end": span.start + len(span.text),
                "chunk_start": start,
                "chunk_end": end,
            }
            b["chunk_ranges"].append(dict(chunk_id=cid, **mapping))
            chunk["source_blocks"].append(dict(page_idx=b["page_idx"], block_idx=b["block_idx"], **mapping))
            if span.kind != "text":
                objs = chunk["objects"]
                if objs and objs[-1]["type"] == span.kind and objs[-1]["end"] == start:
                    objs[-1]["end"] = end
                else:
                    objs.append({"type": span.kind, "start": start, "end": end})
        for i in run:
            b = blocks[i]
            if b["type"] in VISUAL and not b["content"].strip():
                chunk["source_blocks"].append(
                    {"page_idx": b["page_idx"], "block_idx": b["block_idx"], "field": "image_source"}
                )
                b.setdefault("image_chunks", []).append(cid)
        chunks.append(chunk)

    pending = []

    def flush():
        if pending:
            kinds = {p.kind for p in pending}
            plan(pending, [pending[0].block], next(iter(kinds)) if len(kinds) == 1 else "mixed")
            pending.clear()

    for run in groups(blocks):
        parts = list(spans(blocks, run))
        visual = next((blocks[i]["type"] for i in run if blocks[i]["type"] in VISUAL), None)
        sid = blocks[run[0]]["section_id"]
        if pending and (visual or blocks[pending[0].block]["section_id"] != sid):
            flush()
        if not parts:
            for i in run:
                review(blocks[i], "no_text")
            continue
        if visual and count(tokenizer, join(parts)[0], True) <= LIMIT:
            plan(parts, run, visual)
            continue
        table = next((p for p in parts if p.kind == "table"), None)
        if table:
            rows = table_rows(table)
            prefix = [p for p in parts if p != table] + rows[:1]
            packs = pack_rows(prefix, rows[1:], tokenizer)
            if packs:
                shared = {"end": len(join(prefix)[0])}
                plan(prefix + packs[0], run, "table")
                for pack in packs[1:]:
                    plan(pack, run, "table", shared)
                continue
            fragments = table_fragments(parts, table, tokenizer, TARGET)
            if fragments:
                for piece, links in fragments:
                    plan([piece], run, "table", links)
                continue
            pieces = []
        else:
            pieces = partition(parts, tokenizer, TARGET)
            for p in parts:
                if (
                    p.kind in {"equation", "code"}
                    and count(tokenizer, p.text, True) > LIMIT
                    and repeated_text(p.text)
                ):
                    review(blocks[p.block], "suspected_repetition")
        if not pieces or any(
            not join(group)[0].strip() or count(tokenizer, join(group)[0], True) > LIMIT for group in pieces
        ):
            flush()
            for i in run:
                review(blocks[i], "oversized_object")
            continue
        for group in pieces:
            if visual:
                plan(group, run, visual)
            else:
                if pending and count(tokenizer, join(pending + group)[0], True) > TARGET:
                    flush()
                pending.extend(group)
    flush()
    # 先用完整邻接窗口计数。正文超限则细分并重建邻接关系，原子对象最后缩窗。
    for attempt in range(4):
        chunks.clear()
        for block in blocks:
            block["chunk_ranges"].clear()
            block.pop("image_chunks", None)
        for parts, run, kind, shared in plans:
            if kind == "table" and not shared:
                table_index = len(chunks)
            if shared and "end" in shared:
                shared = dict(shared, chunk_index=table_index)
            emit(parts, run, kind, shared)
        if attempt == 3:
            break
        refined = []
        for i, (parts, run, kind, shared) in enumerate(plans):
            if kind in {"text", "mixed"}:
                size = count(tokenizer, embedding_text(doc, i, tokenizer, shrink=False), True)
                body = count(tokenizer, chunks[i]["content"], True)
                if size > LIMIT and body > WINDOW:
                    target = max(WINDOW, body - (size - LIMIT) - 4)
                    smaller = partition(parts, tokenizer, target)
                    if len(smaller) > 1 and all(
                        join(g)[0].strip() and count(tokenizer, join(g)[0], True) <= LIMIT for g in smaller
                    ):
                        for g in smaller:
                            kinds = {p.kind for p in g}
                            refined.append(
                                (g, [g[0].block], next(iter(kinds)) if len(kinds) == 1 else "mixed", None)
                            )
                        continue
            refined.append(plans[i])
        if len(refined) == len(plans):
            break
        plans = refined
    if not chunks:
        raise ValueError("没有可切块的证据")
    validate(doc, tokenizer)
    return doc


def validate(doc, tokenizer):
    """逐字段核对原文覆盖，再移除已完整映射的原文字段。"""
    by_id = {c["chunk_id"]: c for c in doc["chunks"]}
    for b in doc["blocks"]:
        if (
            b["role"] == "evidence"
            and not b["chunk_ranges"]
            and not b.get("image_chunks")
            and not b.get("chunk_reviews")
        ):
            raise ValueError("证据块缺少来源映射或复核记录")
        for field in {r["field"] for r in b["chunk_ranges"]}:
            item = b
            for key in field.split(".")[:-1]:
                item = item[int(key)] if key.isdigit() else item[key]
            pos = 0
            for r in b["chunk_ranges"]:
                if r["field"] != field:
                    continue
                text = by_id[r["chunk_id"]]["content"][r["chunk_start"] : r["chunk_end"]]
                if r["start"] != pos or text != item["content"][pos : r["end"]]:
                    raise ValueError("来源范围不连续或文本不匹配")
                pos = r["end"]
            if pos != len(item["content"]):
                raise ValueError("来源字段未完整覆盖")
            del item["content"]
    for i in range(len(doc["chunks"])):
        embedding_text(doc, i, tokenizer)
