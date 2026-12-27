"""生成本地可独立阅读的问答页。只嵌入被引用的 PDF 页面。"""

import base64
import json
import re
from html import escape
from pathlib import Path

from fiona.utils.config import load_config

STYLE = """
*{box-sizing:border-box}body{margin:0;color:#202f30;background:#f6f5f0;font:16px/1.8 system-ui,sans-serif}
main{max-width:1320px;margin:auto;padding:30px 4vw}header{display:flex;justify-content:space-between;
align-items:center;border-bottom:1px solid #ccd3ce;padding-bottom:16px;color:#326455}
b{letter-spacing:2px}small,summary{color:#456458}h1{font:600 26px/1.45 Georgia,serif}
.layout{display:grid;grid-template-columns:42% 55%;gap:3%}article{position:sticky;top:16px;
max-height:95vh;overflow:auto;align-self:start}p,pre{white-space:pre-wrap;overflow-wrap:anywhere}
a,button{color:#0e6258;font-weight:600;cursor:pointer}a.ref{background:#dbece5;padding:2px 5px;
border-radius:5px;text-decoration:none;margin:0 2px}section{background:white;padding:22px;margin-top:20px;
border:1px solid #dde1db;border-radius:10px;scroll-margin-top:12px}section:target{border-color:#268174}
summary{cursor:pointer}img{width:100%;display:block}.page{position:relative;margin:8px 0}
mark{position:absolute;background:#ffca3545;border:1px solid #dd941460;pointer-events:none}
pre{font:14px/1.65 system-ui;margin:10px 0}textarea{display:block;width:100%;padding:16px;
font:inherit;border-radius:8px;border:1px solid #bacac4}button{margin-top:10px;padding:10px 20px;
background:#115c52;color:white;border:none;border-radius:6px}
@media(max-width:820px){.layout{display:block}article{position:static;max-height:none}main{padding:18px}}
"""


def page_data(path, page):
    import pymupdf

    with pymupdf.open(path) as pdf:
        if not 1 <= page <= len(pdf):
            raise ValueError("PDF 页码超出范围")
        pix = pdf[page - 1].get_pixmap(matrix=pymupdf.Matrix(1.6, 1.6))
        return base64.b64encode(pix.tobytes("png")).decode()


def render(result, pdf_link=None):
    root = load_config().ingestion.papers_dir.resolve()
    answer = escape(result["answer"] or result["reason"])
    answer = re.sub(r"\[(\d+)\]", r'<a class="ref" href="#ref-\1">[\1]</a>', answer)
    cards = []
    for source in result["citations"]:
        number = source["number"]
        path = Path(source["file_path"]).resolve()
        if not path.is_relative_to(root) or path.suffix.lower() != ".pdf":
            raise ValueError("PDF 必须位于论文库内")
        link = pdf_link(path) if pdf_link else path.as_uri()
        heading = escape(source["title"] or source["doc_id"])
        trail = source["section_path"]
        if trail and trail[0] == source["title"]:
            trail = trail[1:]
        section = escape(" › ".join(trail))
        pages = sorted({x["page"] for x in source["locations"]})
        links = " · ".join(
            f'<a target="_blank" rel="noopener" href="{escape(link)}#page={p}">PDF 第 {p} 页 ↗</a>'
            for p in pages
        )
        parts = [
            f'<section id="ref-{number}"><small>证据 {number} · {source["year"]} · {section}</small>',
            f"<h3>{heading}</h3>{links}<pre>{escape(source['content'])}</pre>",
        ]
        coords = source["coordinates"]
        for page in pages:
            parts.append(
                f"<details open><summary>第 {page} 页 · 查看上下文与来源块</summary>"
            )
            if not path.is_file():
                parts.append("本机缺少 PDF 文件</details>")
                continue
            parts.append(
                f'<div class="page"><img alt="第 {page} 页" src="data:image/png;base64,{page_data(path, page)}">'
            )
            boxes = set()
            for loc in source["locations"]:
                if loc["page"] != page or loc["needs_review"] or not loc["bbox"]:
                    continue
                if (
                    coords.get("unit") != "normalized"
                    or coords.get("origin") != "top-left"
                ):
                    continue
                box = tuple(loc["bbox"])
                if len(box) != 4 or box in boxes:
                    continue
                x, y, right, bottom = box
                if 0 <= x < right <= 1 and 0 <= y < bottom <= 1:
                    boxes.add(box)
                    parts.append(
                        f'<mark style="left:{x:.3%};top:{y:.3%};width:{right - x:.3%};height:{bottom - y:.3%}"></mark>'
                    )
            parts.append("</div></details>")
        parts.append('<a href="#question">回到回答 ↑</a></section>')
        cards.append("".join(parts))
    details = escape(
        json.dumps(
            {"trace": result["trace"], "reports": result["reports"]},
            ensure_ascii=False,
            indent=2,
        )
    )
    return f"""<!doctype html><html lang="zh"><meta charset="utf-8">
    <meta name="viewport" content="width=device-width, initial-scale=1">
    <title>Fiona · 文献问答</title><style>{STYLE}</style><main>
    <header><b>FIONA / 文献问答</b><small>{len(cards)} 条引用 · {result["tokens_used"]} tokens · {result["seconds"]} 秒</small></header>
    <div class="layout"><article id="question"><h1>{escape(result["question"])}</h1>
    <small>{"评审通过" if result["status"] == "completed" else "未完成 · 证据或预算受限"}</small>
    <p>{answer}</p><details><summary>检查执行过程和阅读笔记</summary><pre>{details}</pre></details>
    </article><aside>{"".join(cards)}</aside></div></main></html>"""
