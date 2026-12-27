"""只读论文工具。检索模型在同一进程内复用，GPU 调用串行执行。"""

import json
from functools import cached_property, lru_cache
from threading import Lock

from pymysql.cursors import DictCursor

from fiona.citations import MissingSource
from fiona.database import connect
from fiona.utils.config import load_config


def rows(sql, params):
    with (
        connect(load_config().ingestion.registry_path) as db,
        db.cursor(DictCursor) as cur,
    ):
        cur.execute(sql, params)
        return list(cur.fetchall())


class Library:
    def __init__(self, device=None):
        self.device = device
        self.lock = Lock()

    @cached_property
    def models(self):
        from fiona.embedding import Encoder
        from fiona.query import Translator
        from fiona.reranking import Reranker

        return (
            Translator(device=self.device),
            Encoder(device=self.device),
            Reranker(device=self.device),
        )

    @cached_property
    def original_plan(self):
        return lru_cache(maxsize=16)(self.models[0])

    def search(self, question, query, k=10):
        from fiona.retrieval import search

        if not 1 <= k <= 50:
            raise ValueError("精排数量必须在 1 到 50 之间")
        with self.lock:
            translator, encoder, ranker = self.models
            original = self.original_plan(question)
            plan = original if query == question else translator(query)
            plan = {**plan, "filters": original["filters"]}
            return search(
                query,
                lambda _: plan,
                encoder,
                top_k=max(20, k),
                rerank_k=k,
                ranker=ranker,
            )

    def read(self, action, doc_id, target="", offset=0):
        if offset < 0:
            raise ValueError("分页位置无效")
        info = {
            "info": "SELECT doc_id,title,authors,year,venue,abstract FROM papers WHERE doc_id=%s",
            "outline": """SELECT section_id,section_path,parent_id FROM sections
                          WHERE doc_id=%s ORDER BY position_idx""",
            "references": """SELECT reference_idx,title FROM paper_references
                             WHERE doc_id=%s ORDER BY position_idx""",
        }
        if action in info:
            return [], rows(info[action] + " LIMIT 30 OFFSET %s", (doc_id, offset))
        filters = {
            "chunk": "c.chunk_id=%s",
            "neighbors": """ABS(c.position_idx-(SELECT position_idx FROM chunks
                          WHERE chunk_id=%s AND doc_id=c.doc_id))<=1""",
            "section": "c.section_id=%s",
            "figure": "c.chunk_type IN ('image','chart')",
            "table": """(c.chunk_type='table' OR EXISTS (SELECT 1 FROM chunk_objects o
                       WHERE o.chunk_id=c.chunk_id AND o.object_type='table'))""",
            "equation": """(c.chunk_type='equation' OR EXISTS (SELECT 1 FROM chunk_objects o
                          WHERE o.chunk_id=c.chunk_id AND o.object_type='equation'))""",
        }
        where = filters[action]
        args = [doc_id, target, offset] if "%s" in where else [doc_id, offset]
        result = rows(
            """SELECT c.doc_id,c.chunk_id,c.chunk_type,c.content,p.title,p.year,
            p.venue,p.domain,s.section_path,i.fingerprint FROM chunks c
            JOIN papers p USING(doc_id) JOIN index_records i USING(doc_id)
            JOIN sections s ON s.doc_id=c.doc_id AND s.section_id=c.section_id
            WHERE p.state='indexed' AND c.doc_id=%s AND """
            + where
            + " ORDER BY c.position_idx LIMIT 6 OFFSET %s",
            args,
        )
        for row in result:
            row["section_path"] = json.loads(row["section_path"] or "[]")
        return result, []

    def locate(self, evidence):
        result = rows(
            """SELECT p.file_path,d.coordinates,x.page_idx+1 AS page,
            x.block_idx,x.source_field,x.source_start,x.source_end,x.chunk_start,x.chunk_end,
            b.bbox,b.needs_review,b.image_source
            FROM chunk_sources x JOIN blocks b USING(doc_id,page_idx,block_idx)
            JOIN index_records i USING(doc_id) JOIN papers p USING(doc_id)
            JOIN document_info d USING(doc_id) JOIN chunks c USING(doc_id,chunk_id)
            WHERE x.doc_id=%s AND x.chunk_id=%s AND i.fingerprint=%s AND p.state='indexed'
            AND BINARY c.content=BINARY %s ORDER BY x.position_idx""",
            tuple(
                evidence[k] for k in ("doc_id", "chunk_id", "fingerprint", "content")
            ),
        )
        if not result:
            raise MissingSource("原文已变化或无法定位，请重新检索")
        for item in result:
            path = item.pop("file_path")
            coords = json.loads(item.pop("coordinates"))
            item["bbox"] = json.loads(item["bbox"] or "null")
        return {"file_path": path, "coordinates": coords, "locations": result}
