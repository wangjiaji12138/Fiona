"""本地 MinerU Standard 试验。"""

import os
from pathlib import Path

from fiona.parsing.trial import run_trial


def parse(path: Path, out: Path) -> int:
    os.environ["MINERU_MODEL_SOURCE"] = "local"
    os.environ["MINERU_MODEL_SMALL_BACKEND"] = "onnx"
    os.environ["MINERU_MODEL_ONNX_DEVICE"] = "cpu"
    from mineru.config import VlmConfig
    from mineru.parser import parse as convert
    from mineru.parser.writer import FileBasedDataWriter

    result = convert(path, tier="standard", ocr_mode="auto", vlm_config=VlmConfig(engine="llama-cpp"))
    result.save(FileBasedDataWriter(str(out)))
    (out / "middle_json.json").rename(out / "document.json")
    (out / "markdown.md").rename(out / "document.md")
    return len(result.pages)


if __name__ == "__main__":
    raise SystemExit(run_trial("mineru", parse, {"tier": "standard", "ocr": "auto", "backend": "onnx-cpu + llama.cpp"}))
