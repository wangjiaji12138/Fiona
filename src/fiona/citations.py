"""将草稿里的内部证据键转换为按首次出现编号的 Chunk 引用。"""

import re

REFERENCE = re.compile(r"\[(E[0-9a-f]{16})\]")


class MissingSource(Exception):
    """原文版本或来源位置不可用。"""


def cited_ids(answer, pool):
    ids = list(dict.fromkeys(REFERENCE.findall(answer)))
    if (
        not ids
        or not set(ids).issubset(pool)
        or re.search(r"[\[\]【】]", REFERENCE.sub("", answer))
    ):
        raise ValueError("请只使用已给出的完整证据键，每项事实后单独用英文方括号标注")
    return ids


def resolve(answer, pool, library):
    ids = cited_ids(answer, pool)
    numbers = {key: i for i, key in enumerate(ids, 1)}
    sources = [
        dict(number=n, evidence_id=key, **pool[key], **library.locate(pool[key]))
        for key, n in numbers.items()
    ]
    return REFERENCE.sub(lambda m: f"[{numbers[m[1]]}]", answer), sources
