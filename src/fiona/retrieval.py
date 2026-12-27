"""双路召回、RRF 融合、MySQL 证据回查和精排。"""

import json

from pymysql.cursors import DictCursor

from fiona.database import connect
from fiona.qdrant import qdrant
from fiona.query import validate_filters
from fiona.reranking import Reranker, rerank
from fiona.utils.config import load_config


def recall(plan, encoder, limit):
    validate_filters(plan["filters"])
    conditions = [
        {"key": key, "range": value}
        if isinstance(value, dict)
        else {"key": key, "match": {"value": value}}
        for key, value in plan["filters"].items()
    ]
    queries = []
    for name, query in (
        ("dense", encoder.query(plan["query_en"]).tolist()),
        ("sparse", {"text": " ".join(plan["keywords"]), "model": "qdrant/bm25"}),
    ):
        request = {"using": name, "query": query, "limit": limit, "with_payload": True}
        if conditions:
            request["filter"] = {"must": conditions}
        queries.append(request)
    result = qdrant("POST", "/points/query/batch", {"searches": queries})
    return result[0]["points"], result[1]["points"]


def fuse(dense, sparse):
    hits = {}
    for name, points in (("dense", dense), ("sparse", sparse)):
        for rank, point in enumerate(points, 1):
            payload = point["payload"]
            key = tuple(payload[k] for k in ("doc_id", "chunk_id", "fingerprint"))
            hit = hits.setdefault(
                key, {"dense_rank": None, "sparse_rank": None, "rrf_score": 0.0}
            )
            hit[name + "_rank"] = rank
            hit["rrf_score"] += 1 / (60 + rank)
    return sorted(hits.items(), key=lambda item: -item[1]["rrf_score"])


def hydrate(cur, ranked, signature, top_k):
    if not ranked:
        return []
    ids = tuple(key[1] for key, _ in ranked)
    cur.execute(
        """
        SELECT c.doc_id,c.chunk_id,c.chunk_type,c.content,p.title,p.year,p.venue,p.domain,
               s.section_path,i.fingerprint
        FROM chunks c JOIN papers p ON p.doc_id=c.doc_id
        JOIN index_records i ON i.doc_id=c.doc_id
        JOIN sections s ON s.doc_id=c.doc_id AND s.section_id=c.section_id
        WHERE p.state='indexed' AND i.model=%s AND c.chunk_id IN %s
    """,
        (signature, ids),
    )
    rows = {(r["doc_id"], r["chunk_id"], r["fingerprint"]): r for r in cur.fetchall()}
    results = []
    for key, scores in ranked:
        if key not in rows:
            continue
        row = rows[key]
        row["section_path"] = json.loads(row["section_path"] or "[]")
        row["scores"] = scores
        results.append(row)
        if len(results) == top_k:
            break
    return results


def search(
    question, translator, encoder, *, limit=50, top_k=20, rerank_k=4, ranker=None
):
    if min(limit, top_k) < 1 or (rerank_k is not None and rerank_k < 1):
        raise ValueError("召回数量和返回数量必须为正数")
    plan = translator(question)
    ranked = fuse(*recall(plan, encoder, limit))
    with (
        connect(load_config().ingestion.registry_path) as db,
        db.cursor(DictCursor) as cur,
    ):
        results = hydrate(cur, ranked, encoder.signature, top_k)
    if rerank_k is not None and results:
        if ranker is None:
            ranker = Reranker(device=encoder.device)
        results = rerank(plan["query_en"], results, ranker, rerank_k)
    return {"question": question, "plan": plan, "results": results}
