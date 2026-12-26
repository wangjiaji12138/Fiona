"""本地 MinerU Standard 解析。"""

import os
from pathlib import Path


def parse(path: Path, out: Path) -> int:
    os.environ["MINERU_MODEL_SOURCE"] = "local"
    os.environ["MINERU_MODEL_SMALL_BACKEND"] = "onnx"
    os.environ.setdefault("MINERU_MODEL_ONNX_DEVICE", "auto")
    from mineru.config import VlmConfig
    from mineru.parser import parse as convert
    from mineru.parser.writer import FileBasedDataWriter

    result = convert(path, tier="standard", ocr_mode="auto", vlm_config=VlmConfig(engine="llama-cpp"))
    result.save(FileBasedDataWriter(str(out)))
    (out / "middle_json.json").rename(out / "document.json")
    (out / "markdown.md").rename(out / "document.md")
    return len(result.pages)
