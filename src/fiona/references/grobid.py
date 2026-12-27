"""调用本机 GROBID，禁用外部书目补全。"""

import re
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import ProxyHandler, build_opener
from xml.etree import ElementTree as ET

from .entries import Entry

API = "http://127.0.0.1:8070/api/"
LOCAL = build_opener(ProxyHandler({}))


def check_service():
    with LOCAL.open(API + "isalive", timeout=5) as response:
        if response.read().strip() != b"true":
            raise ValueError("本地 GROBID 未就绪")


def extract_title(xml: bytes) -> str | None:
    root = ET.fromstring(xml)
    analytic = root.find(".//{*}analytic")
    if analytic is not None:
        title = analytic.find("{*}title")
    else:
        title = root.find(".//{*}monogr/{*}title[@level='m']")
    if title is not None:
        return " ".join("".join(title.itertext()).split()) or None
    return None


def parse_entry(entry: Entry) -> str | None:
    text = re.sub(r"^\[[^\]]{1,100}(?:19|20)\d\d[a-z]?\]\s*", "", entry.text)
    text = re.sub(r"\[([^\]]+)\]\(https?://[^)]+\)", r"\1", text).replace("**", "")
    data = urlencode({"citations": text, "consolidateCitations": 0}).encode()
    try:
        with LOCAL.open(API + "processCitation", data, timeout=60) as response:
            xml = response.read()
        title = extract_title(xml) if xml else None
    except (HTTPException, OSError, ET.ParseError):
        entry.issues.append("parse_failed")
        return None
    if not title:
        entry.issues.append("missing_title")
    elif (len(title) < 5 or len(title) > 240 or title + ": " in text
          or title.lower().startswith(("http", "proceedings of"))):
        entry.issues.append("check_title")
    return title
