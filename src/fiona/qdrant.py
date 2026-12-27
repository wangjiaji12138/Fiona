"""本机论文索引的公共 HTTP 客户端。"""

import json
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

from fiona.utils.config import load_config

ROOT = load_config().project.root
COLLECTION = "http://127.0.0.1:6333/collections/paper_chunks"
HTTP = build_opener(ProxyHandler({}))


def qdrant(method, path="", body=None):
    key = (ROOT / "data/private/qdrant.env").read_text().strip().split("=", 1)[1]
    req = Request(
        COLLECTION + path,
        method=method,
        headers={"api-key": key, "Content-Type": "application/json"},
        data=None if body is None else json.dumps(body, allow_nan=False).encode(),
    )
    try:
        with HTTP.open(req, timeout=120) as response:
            return json.load(response)["result"]
    except HTTPError as exc:
        raise RuntimeError(exc.read().decode()[:500]) from exc
