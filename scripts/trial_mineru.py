"""本地 MinerU Standard 试验。"""

import os

from fiona.parsing.mineru import parse
from fiona.parsing.trial import run_trial

if __name__ == "__main__":
    os.environ["MINERU_MODEL_ONNX_DEVICE"] = "cpu"
    raise SystemExit(run_trial("mineru", parse, {"tier": "standard", "ocr": "auto", "backend": "onnx-cpu + llama.cpp"}))
