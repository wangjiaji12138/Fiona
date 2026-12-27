"""固定查询计划，分别统计论文和证据块的检索质量。"""

import hashlib
import json
from statistics import mean

from fiona.query import parse_plan
from fiona.reranking import rerank
from fiona.retrieval import fuse, hydrate, recall


def metrics(rows, evidence):
    def score(key):
        targets = {key(row) for row in evidence}
        ranked = [key(row) for row in rows]
        first = next((i for i, item in enumerate(ranked, 1) if item in targets), None)
        return {
            "recall": len(targets.intersection(ranked)) / len(targets),
            "hit": int(first is not None),
            "first_rank": first,
        }

    return {
        "paper": score(lambda row: row["doc_id"]),
        "chunk": score(lambda row: (row["doc_id"], row["chunk_id"])),
        "papers": len({row["doc_id"] for row in rows if row["doc_id"] is not None}),
    }


def evaluate(cases, cur, encoder, ranker):
    if not cases:
        raise ValueError("题集为空")
    cur.execute(
        """SELECT doc_id, fingerprint FROM index_records JOIN papers USING(doc_id)
           WHERE state='indexed' AND model=%s ORDER BY doc_id""",
        (encoder.signature,),
    )
    corpus = {row["doc_id"]: row["fingerprint"] for row in cur.fetchall()}
    details = []
    for case in cases:
        evidence = case["evidence"]
        if not evidence or any(
            corpus.get(row["doc_id"]) != row["fingerprint"] for row in evidence
        ):
            raise ValueError(f"缺少标注或索引版本不匹配：{case['question']}")
        plan = parse_plan(json.dumps(case["plan"]), case["question"])
        dense, sparse = recall(plan, encoder, 50)
        candidates = hydrate(cur, fuse(dense, sparse), encoder.signature, 20)
        stages = {
            "dense@50": [p["payload"] for p in dense],
            "bm25@50": [p["payload"] for p in sparse],
            "rrf@20": candidates,
            "rrf@4": candidates[:4],
            "rerank@4": rerank(plan["query_en"], candidates, ranker, 4),
        }
        scores = {}
        for stage, rows in stages.items():
            # 无效点仍占原召回名次，不能以旧版本证据得分。
            valid = [
                row if corpus.get(row["doc_id"]) == row["fingerprint"]
                else {"doc_id": None, "chunk_id": None}
                for row in rows
            ]
            scores[stage] = metrics(valid, evidence)
            scores[stage]["chunk_ids"] = [row["chunk_id"] for row in valid]
        details.append({**case, "scores": scores})

    summary = {}
    for stage in details[0]["scores"]:
        results = [item["scores"][stage] for item in details]
        summary[stage] = {
            f"{level}_{metric}": mean(row[level][metric] for row in results)
            for level in ("paper", "chunk")
            for metric in ("recall", "hit")
        }
    return {
        "corpus_sha256": hashlib.sha256(json.dumps(corpus).encode()).hexdigest(),
        "paper_count": len(corpus),
        "encoder": encoder.signature,
        "reranker": str(ranker.path),
        "summary": summary,
        "cases": details,
    }
