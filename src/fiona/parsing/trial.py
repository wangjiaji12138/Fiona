"""对相同的登记文献运行本地解析试验，不更新登记表。"""

import argparse
import json
import re
import sys
import time
import traceback
from collections.abc import Callable
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote

from fiona.ingestion.repository import PaperRepository
from fiona.utils.config import load_config

SAMPLES = (
    "Traditional-ST-2019-AAAI-ASTGCN",
    "Others-2017-NeurIPS-Attention-Is-All-You-Need",
    "ST-LLM-2024-KDD-UrbanGPT",
)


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


def run_trial(
    name: str, parse: Callable[[Path, Path], int], options: dict[str, str]
) -> int:
    parser = argparse.ArgumentParser(description=f"{name} 本地对照试验")
    parser.add_argument("--doc-id", action="append", choices=SAMPLES)
    parser.add_argument("--output", type=Path, help="可选的新试验目录，不覆盖已有结果")
    args = parser.parse_args()
    config = load_config()
    root = args.output or config.project.root / "data/parser_trials"
    if root.resolve().is_relative_to(config.ingestion.papers_dir):
        parser.error("输出目录不能位于原始文献库内")
    repo = PaperRepository(config.ingestion.registry_path)
    repo.load()
    failed = False
    for key in args.doc_id or SAMPLES:
        folder = root / key / name
        try:
            paper = repo.get(key)
            if folder.exists():
                raise FileExistsError(f"{folder} 已存在，请使用 --output 指定新目录")
            folder.parent.mkdir(parents=True, exist_ok=True)
            print(f"{name} | {key}", flush=True)
            with TemporaryDirectory(dir=folder.parent) as temp:
                out = Path(temp) / name
                (out / "images").mkdir(parents=True)
                start = time.monotonic()
                count = parse(Path(paper.file_path), out)
                elapsed = round(time.monotonic() - start, 2)
                check_export(out, count)
                report = {
                    "doc_id": key, "parser": name, "version": version(name),
                    "options": options, "pages": count, "seconds": elapsed,
                }
                (out / "trial.json").write_text(
                    json.dumps(report, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
                )
                out.rename(folder)
                print(f"{count} 页，{elapsed} 秒 | {folder}", flush=True)
        except Exception:
            failed = True
            print(f"{key} 失败", file=sys.stderr)
            traceback.print_exc()
    return int(failed)
