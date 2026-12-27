"""运行一次文献问答，标准输出为含引用和执行记录的 JSON。"""

import argparse
import json

from fiona.library import Library
from fiona.workflow import ask


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("question")
    parser.add_argument("--device")
    parser.add_argument("--html", help="另存带引用和 PDF 预览的本地 HTML")
    parser.add_argument("--budget", type=int, default=240000)
    parser.add_argument("--steps", type=int, default=5)
    parser.add_argument("--rounds", type=int, default=3)
    parser.add_argument("--revisions", type=int, default=2)
    args = vars(parser.parse_args())
    html = args.pop("html")
    result = ask(library=Library(args.pop("device")), **args)
    if html:
        from pathlib import Path

        from fiona.viewer import render

        Path(html).write_text(render(result), encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
