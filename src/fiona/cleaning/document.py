"""按 MinerU 阅读顺序对齐 Fiona 索引，分流内容，不改写原文。"""

import re

LAYOUT = {"header", "footer", "page_number"}
FRONT_END = re.compile(
    r"^(?:abstract\b|摘\s*要|key\s*words\b|index terms\b|关键词|additional key words\b"
    r"|(?:1|i)\.?\s+introduction\b)", re.I
)
INFO_TITLE = re.compile(
    r"^(?:(?:\d+|[ivx]+)\.?\s+)?(?:references|bibliography|参考文献|致谢|"
    r"acknowledg(?:e)?ments?(?: and disclosure of funding)?"
    r"|author contributions|credit authorship contribution statement|acm reference format)[:：.]?$", re.I
)


def aligned_blocks(content: dict, index: dict):
    for i, (page, lookup) in enumerate(zip(content["pages"], index["pages"], strict=True)):
        if page["page_idx"] != i or lookup["page_idx"] != i:
            raise ValueError(f"页索引不一致 page_idx={i}")
        for j, (block, loc) in enumerate(zip(page["blocks"], lookup["blocks"], strict=True)):
            if (loc["block_idx"] != j or block["type"] != loc["type"]
                    or (loc["bbox"] is not None and block.get("bbox") != loc["bbox"])
                    or (loc["bbox"] is None and not loc["needs_review"])):
                raise ValueError(f"块定位不一致 page_idx={i} block_idx={j}")
            yield {**block, "page_idx": i, "block_idx": j, "bbox": loc["bbox"],
                   "section_path": loc["section"], "needs_review": loc["needs_review"]}


def clean_document(doc_id: str, content: dict, index: dict) -> dict:
    if index["doc_id"] != doc_id or not content["is_full_document"]:
        raise ValueError("文献标识不匹配或解析不完整")
    blocks = list(aligned_blocks(content, index))
    if not blocks:
        raise ValueError("缺少文档块")

    # ACM 下载封面含出版信息，论文在下一页重新排印题名。
    has_cover = (any(b["page_idx"] == 0 and b["type"] == "header"
                     and b["content"].startswith("PDF Download") for b in blocks)
                 and any(b["page_idx"] == 1 and b["type"] == "doc_title" for b in blocks))
    first_page = 1 if has_cover else 0
    # 有明确摘要起点时，较长的署名和单位列表也保留在文档信息中。
    abstract_start = next((i for i, b in enumerate(blocks)
                           if b["page_idx"] == first_page and b["type"] in {"paragraph_title", "text"}
                           and re.match(r"^(?:abstract\b|摘\s*要)", b["content"].replace("**", "").strip(), re.I)), None)
    front = False
    info_section = False
    for i, block in enumerate(blocks):
        kind = block["type"]
        text = block["content"].replace("**", "").strip()
        role = "evidence"
        if kind in LAYOUT:
            role = "layout"
        elif block["page_idx"] < first_page and kind != "page_footnote":
            role = "metadata"
        elif kind == "doc_title":
            front = block["page_idx"] == first_page
            info_section = False
            if front or not text.lower().startswith(("appendix", "supplement", "附录")):
                role = "metadata"
        elif kind == "paragraph_title":
            front = False
            info_section = bool(INFO_TITLE.fullmatch(text))
            if info_section:
                role = "metadata"
        elif kind == "aside_text" and not text.lower().startswith("arxiv:"):
            block["needs_review"] = True
            block["review_reason"] = "uncertain_aside"
        elif kind in {"ref_text", "aside_text"}:
            role = "metadata"
        elif kind == "text":
            if front and (block["page_idx"] > first_page or FRONT_END.match(text)):
                front = False
            if front and len(text) > 400 and (abstract_start is None or i > abstract_start):
                # 无显式摘要标题时，避免将长段正文归入署名区。
                front = False
                block["needs_review"] = True
                block["review_reason"] = "uncertain_front_matter"
            if front or info_section:
                role = "metadata"
        block["role"] = role
    return {"doc_id": doc_id, "coordinates": index["coordinates"], "blocks": blocks}
