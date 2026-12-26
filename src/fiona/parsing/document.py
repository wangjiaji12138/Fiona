"""校验 MinerU 两份原生结果，生成 Fiona 阅读顺序与定位索引。"""

import json
from pathlib import Path

from .metadata import extract_metadata
from .validation import check_export


def pdf_rotations(path: Path) -> list[int]:
    from pypdf import PdfReader

    with path.open("rb") as stream:
        return [page.rotation % 360 for page in PdfReader(stream).pages]


def check_images(value, root: Path) -> None:
    if isinstance(value, list):
        for item in value:
            check_images(item, root)
    elif isinstance(value, dict):
        for key, item in value.items():
            if key in ("image_source", "image_path") and item:
                path = (root / item).resolve()
                if (Path(item).is_absolute() or not path.is_relative_to(root.resolve() / "images")
                        or not path.is_file() or not path.stat().st_size):
                    raise ValueError(f"图片引用无效：{item}")
            else:
                check_images(item, root)


def build_index(out: Path, doc_id: str, rotations: list[int]) -> dict:
    check_export(out, len(rotations))
    middle, content = [json.loads((out / name).read_text(encoding="utf-8"))
                       for name in ("document.json", "structured_content.json")]
    producer = middle["metadata"]["producer"]
    if (producer["name"] != "mineru" or not producer["version"]
            or not middle["is_full_document"] or not content["is_full_document"]
            or middle["metadata"] != content["metadata"] or middle["extensions"] != content["extensions"]):
        raise ValueError("解析器、文档属性或完整性不符")
    for data in (middle, content):
        check_images(data["pages"], out)
    ext = content["extensions"]
    sizes = {p["page_idx"]: p for p in ext["docvortex_layout"]["pages"]}
    transforms = ext.get("mineru_source_transforms", {})
    pages = []
    sections = {}
    for i, (raw, page, rotation) in enumerate(zip(middle["pages"], content["pages"], rotations, strict=True)):
        if raw["page_idx"] != i or page["page_idx"] != i:
            raise ValueError(f"物理第 {i+1} 页索引异常")
        size = sizes[i]
        blocks = []
        printed = []
        for j, (source, block) in enumerate(zip(raw["blocks"], page["blocks"], strict=True)):
            kind = block["type"]
            bbox = block.get("bbox")
            if kind != source["type"] or bbox != source.get("bbox"):
                raise ValueError(f"物理第 {i+1} 页第 {j+1} 块不一致")
            if kind in ("doc_title", "paragraph_title"):
                level = block.get("level") or (1 if kind == "doc_title" else 2)
                sections = {k: v for k, v in sections.items() if k < level}
                sections[level] = block["content"]
            if kind == "page_number":
                printed.append(block["content"])
            valid = (isinstance(bbox, list) and len(bbox) == 4
                     and all(isinstance(x, (float, int)) for x in bbox)
                     and 0 <= bbox[0] < bbox[2] <= 1 and 0 <= bbox[1] < bbox[3] <= 1)
            blocks.append({"block_idx": j, "type": kind, "section": list(sections.values()),
                           "bbox": bbox if valid else None,
                           "needs_review": not valid or bool(rotation) or str(i) in transforms})
        pages.append({"page_idx": i, "page_number": i + 1, "printed_numbers": printed,
                      "width_pt": size["width_pt"], "height_pt": size["height_pt"],
                      "pdf_rotation": rotation, "blocks": blocks})
    if not any(p["blocks"] for p in pages):
        raise ValueError("缺少文档内容块")
    return {"doc_id": doc_id, "parser": producer, "metadata": extract_metadata(content),
            "coordinates": {"origin": "top-left", "unit": "normalized", "frame": "mineru"},
            "pages": pages}
