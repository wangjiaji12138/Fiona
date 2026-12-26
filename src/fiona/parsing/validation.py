"""解析产物可移植性检查。"""

import json
import re
from pathlib import Path
from urllib.parse import unquote


def check_export(out: Path, count: int) -> None:
    """检查交付文件及图片引用，不评价论文内容。"""
    markdown = (out / "document.md").read_text(encoding="utf-8")
    raw = (out / "document.json").read_text(encoding="utf-8")
    if count <= 0 or len(json.loads(raw)["pages"]) != count or not markdown.strip():
        raise ValueError("原生 JSON 页数异常或 Markdown 为空")
    if str(out.resolve()) in raw or str(out.resolve()) in markdown:
        raise ValueError("导出结果引用了临时目录")
    for link in re.findall(r"!\[[^\]]*\]\(([^)]+)\)", markdown):
        image = (out / unquote(link)).resolve()
        if not image.is_relative_to(out.resolve()) or not image.is_file():
            raise ValueError(f"图片无法随文档移动：{link}")
