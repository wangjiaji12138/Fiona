"""按篇写入结构化数据和混合检索索引。"""

import argparse
import hashlib
import json
import uuid
from urllib.error import HTTPError
from urllib.request import ProxyHandler, Request, build_opener

import numpy as np

from fiona.database import connect, load_rows
from fiona.utils.config import load_config

CONFIG = load_config()
ROOT = CONFIG.project.root
CLIENT = CONFIG.ingestion.registry_path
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


def encoded(value):
    return None if value is None else json.dumps(value, ensure_ascii=False)


def insert_document(cur, d):
    key = d["doc_id"]
    cur.execute("DELETE FROM document_info WHERE doc_id=%s", (key,))
    cur.execute(
        "INSERT INTO document_info VALUES (%s,%s,%s)",
        (key, encoded(d["coordinates"]), d["index_source"]),
    )

    def batch(table, rows):
        rows = list(rows)
        if rows:
            placeholders = ",".join(["%s"] * len(rows[0]))
            cur.executemany(f"INSERT INTO {table} VALUES ({placeholders})", rows)

    batch(
        "sections",
        (
            (
                key,
                s["section_id"],
                i,
                s["name"],
                encoded(s["section_path"]),
                s["parent_id"],
            )
            for i, s in enumerate(d["sections"].values())
        ),
    )
    blocks = []
    for i, block in enumerate(d["blocks"]):
        b = block.copy()
        blocks.append(
            (
                key,
                b.pop("page_idx"),
                b.pop("block_idx"),
                i,
                b.pop("section_id", None),
                b.pop("type"),
                b.pop("role", None),
                b.pop("content", None),
                encoded(b.pop("bbox", None)),
                b.pop("image_source", None),
                b.pop("needs_review", None),
                encoded(b),
            )
        )
    batch("blocks", blocks)
    chunks = d["chunks"]
    batch(
        "chunks",
        (
            (
                c["chunk_id"],
                key,
                i,
                c["section_id"],
                c["chunk_type"],
                c["content"],
                encoded(c.get("shared_prefix")),
                encoded(c.get("table_fragment")),
            )
            for i, c in enumerate(chunks)
        ),
    )
    batch(
        "chunk_sources",
        (
            (
                key,
                c["chunk_id"],
                i,
                s["page_idx"],
                s["block_idx"],
                s["field"],
                s.get("start"),
                s.get("end"),
                s.get("chunk_start"),
                s.get("chunk_end"),
            )
            for c in chunks
            for i, s in enumerate(c["source_blocks"])
        ),
    )
    batch(
        "chunk_objects",
        (
            (c["chunk_id"], i, o["type"], o["start"], o["end"])
            for c in chunks
            for i, o in enumerate(c["objects"])
        ),
    )
    batch(
        "paper_references",
        ((key, i, r["index"], r["title"]) for i, r in enumerate(d["references"])),
    )


def sync_points(d, vectors, fingerprint):
    points = []
    for c, v in zip(d["chunks"], vectors, strict=True):
        payload = {k: c[k] for k in ("doc_id", "chunk_id", "section_id", "chunk_type")}
        payload.update({k: d["metadata"][k] for k in ("year", "domain", "venue")})
        payload.update(
            section_title=d["sections"][c["section_id"]]["name"],
            fingerprint=fingerprint,
        )
        points.append(
            {
                "id": str(uuid.uuid5(uuid.NAMESPACE_URL, "fiona:" + c["chunk_id"])),
                "payload": payload,
                "vector": {
                    "dense": v.tolist(),
                    "sparse": {"text": c["content"], "model": "qdrant/bm25"},
                },
            }
        )
    for i in range(0, len(points), 64):
        qdrant("PUT", "/points?wait=true", {"points": points[i : i + 64]})
    match = {"must": [{"key": "doc_id", "match": {"value": d["doc_id"]}}]}
    qdrant(
        "POST",
        "/points/delete?wait=true",
        {"filter": {**match, "must_not": [{"has_id": [p["id"] for p in points]}]}},
    )
    count = qdrant("POST", "/points/count", {"filter": match, "exact": True})["count"]
    if count != len(points):
        raise RuntimeError("Qdrant 块数不匹配")


def store(db, row, force):
    key = row["doc_id"]
    root = ROOT / "data/processed"
    folder = root / key
    if folder.resolve() != folder or folder.parent != root:
        raise ValueError("文献路径异常")
    raw = (folder / "document.json").read_bytes()
    d = json.loads(raw)
    ids = [c["chunk_id"] for c in d["chunks"]]
    with np.load(folder / "embeddings.npz", allow_pickle=False) as data:
        model = data["model"].item()
        fingerprint = hashlib.sha256(raw + model.encode()).hexdigest()
        if (
            data["doc_id"].item() != key
            or d["doc_id"] != key
            or not ids
            or any(c["doc_id"] != key for c in d["chunks"])
            or any(row[k] != v for k, v in d["metadata"].items())
            or data["fingerprint"].item() != fingerprint
            or data["chunk_ids"].tolist() != ids
        ):
            raise ValueError(f"{key} 登记信息、切块或向量不一致")
        vectors = data["vectors"]
    if (
        vectors.shape != (len(ids), 2560)
        or vectors.dtype != np.float32
        or not np.allclose(np.linalg.norm(vectors, axis=1), 1, atol=1e-5)
    ):
        raise ValueError(f"{key} 向量无效")
    with db.cursor() as cur:
        cur.execute("SELECT fingerprint FROM index_records WHERE doc_id=%s", (key,))
        if not force and row["state"] == "indexed" and cur.fetchone() == (fingerprint,):
            db.commit()
            return 0
        cur.execute("UPDATE papers SET state='chunked' WHERE doc_id=%s", (key,))
        db.commit()
        insert_document(cur, d)
        sync_points(d, vectors, fingerprint)
        cur.execute(
            "INSERT INTO index_records(doc_id,fingerprint,model,chunk_count) VALUES (%s,%s,%s,%s)",
            (key, fingerprint, model, len(ids)),
        )
        cur.execute("UPDATE papers SET state='indexed' WHERE doc_id=%s", (key,))
        db.commit()
        return len(ids)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--force", action="store_true")
    args = parser.parse_args()
    fresh = not qdrant("GET", "/exists")["exists"]
    if fresh:
        qdrant(
            "PUT",
            body={
                "vectors": {"dense": {"size": 2560, "distance": "Cosine"}},
                "sparse_vectors": {"sparse": {"modifier": "idf"}},
            },
        )
    with connect(CLIENT) as db, db.cursor() as cur:
        cur.execute("SELECT GET_LOCK('fiona.store',0)")
        if cur.fetchone() != (1,):
            raise RuntimeError("已有导入任务")
        for row in load_rows(CLIENT):
            if row["state"] in ("chunked", "indexed"):
                print(row["doc_id"], store(db, row, args.force or fresh), flush=True)


if __name__ == "__main__":
    main()
