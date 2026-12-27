"""从原文字符范围生成窗口，所有长度均以实际分词结果为准。"""

import re
from html import unescape
from pathlib import Path

MODEL = Path("~/.cache/fiona/embedding/Qwen3-Embedding-4B")
LIMIT = 512
WINDOW = 64
PLACEHOLDERS = {"equation": "[公式]", "table": "[表格]", "code": "[代码]"}


def load_tokenizer(path=MODEL):
    from transformers import AutoTokenizer

    tokenizer = AutoTokenizer.from_pretrained(path.expanduser(), local_files_only=True, use_fast=True)
    if not tokenizer.is_fast:
        raise ValueError("切块需要支持 offset_mapping 的快速分词器")
    return tokenizer


def count(tokenizer, text, special=False):
    return len(tokenizer.encode(text, add_special_tokens=special, truncation=False))


def clip(tokenizer, text, budget, left=False):
    """保留原字符，不对截断的字节序列做 decode。"""
    if budget <= 0:
        return ""
    offsets = tokenizer(text, add_special_tokens=False, truncation=False, return_offsets_mapping=True)[
        "offset_mapping"
    ]
    if len(offsets) <= budget:
        return text
    for size in range(budget, 0, -1):
        part = text[offsets[-size][0] :] if left else text[: offsets[size - 1][1]]
        if count(tokenizer, part) <= budget:
            return part
    return ""


def window(tokenizer, chunk, left, budget=WINDOW):
    content = chunk["content"]
    parts = []
    start = 0
    for obj in chunk["objects"]:
        if start < obj["start"]:
            parts.append((content[start : obj["start"]], False))
        parts.append((PLACEHOLDERS[obj["type"]], True))
        start = obj["end"]
    if start < len(content):
        parts.append((content[start:], False))
    result = []
    for text, placeholder in reversed(parts) if left else parts:
        if budget <= 0:
            break
        if placeholder:
            result.append(text)
        else:
            piece = clip(tokenizer, text, budget, left)
            result.append(piece)
            budget -= count(tokenizer, piece)
            if piece != text:
                break
    return "".join(reversed(result) if left else result)


def embedding_text(document, index, tokenizer, *, shrink=True):
    """index 是 chunks 数组下标。当前块不做截断。"""
    chunks = document["chunks"]
    chunk = chunks[index]
    body = chunk["content"]
    if "shared_prefix" in chunk:
        ref = chunk["shared_prefix"]
        body = chunks[ref["chunk_index"]]["content"][: ref["end"]] + body

    if "table_fragment" in chunk:
        hint = table_hint(chunks, index, tokenizer)
        if hint:
            body = hint + "\n" + body

    def neighbor(delta, budget):
        pos = index + delta
        if not budget or not 0 <= pos < len(chunks):
            return ""
        other = chunks[pos]
        if other["section_id"] == chunk["section_id"]:
            return window(tokenizer, other, delta < 0, budget)
        name = document["sections"][other["section_id"]]["name"]
        label = "上一" if delta < 0 else "下一"
        return f"[{label}块所属章节] {name}" if name else ""

    budgets = [WINDOW, WINDOW]
    sides = [neighbor(-1, WINDOW), neighbor(1, WINDOW)]
    while True:
        text = "\n".join(v for v in (sides[0], body, sides[1]) if v)
        if not shrink or count(tokenizer, text, True) <= LIMIT:
            return text
        if not any(sides):
            raise ValueError(f"{chunk['chunk_id']} 本体超限")
        # 优先缩短更长的一侧，保留另一侧仍能容纳的提示。
        side = max(range(2), key=lambda i: count(tokenizer, sides[i]))
        budgets[side] //= 2
        sides[side] = neighbor((-1, 1)[side], budgets[side])


def table_hint(chunks, index, tokenizer):
    info = chunks[index]["table_fragment"]
    base = index - info["offset"]
    body = chunks[index]["content"]
    hints = []
    for name, size in (("caption", 48), ("row", 24), ("header", LIMIT)):
        spans = info["links"].get(name, [])
        values = []
        for j, a, b in spans:
            raw = chunks[base + j]["content"][a:b]
            values.append(
                unescape(re.sub(r"</?(?:table|tbody|thead|tr|td|th)\b[^>]*>", " ", raw, flags=re.IGNORECASE))
            )
        value = " ".join(" ".join(values).split())
        if value:
            available = LIMIT - count(tokenizer, "\n".join([*hints, body]), True) - 4
            budget = min(available, size)
            if budget < 4:
                continue
            candidate = clip(tokenizer, value, budget)
            if candidate != value:
                candidate = clip(tokenizer, value, budget - 3) + "…"
            if count(tokenizer, "\n".join([*hints, candidate, body]), True) <= LIMIT:
                hints.append(candidate)
    return "\n".join(hints)
