"""研究任务的 LangGraph 状态与并行分支合并规则。"""

import hashlib
import json
from typing import Annotated, Literal, NotRequired, TypedDict, TypeVar


class Evidence(TypedDict):
    doc_id: str
    chunk_id: str
    fingerprint: str
    content: str
    section_path: list[str]
    title: str | None
    year: int
    venue: str
    domain: str
    chunk_type: str


class Task(TypedDict):
    task_id: str
    objective: str
    round_id: int
    token_budget: int
    query: NotRequired[str]
    k: NotRequired[int]
    weight: NotRequired[int]


class Note(TypedDict):
    text: str
    evidence_ids: list[str]


class Report(TypedDict):
    task: Task
    notes: list[Note]
    gaps: list[str]
    tokens_used: int


class Review(TypedDict):
    version: int
    decision: Literal["PASS", "REVISE", "NEED_EVIDENCE", "REPLAN"]
    reason: str


T = TypeVar("T")


def merge_records(left: dict[str, T], right: dict[str, T]) -> dict[str, T]:
    """相同写入可重放。相同标识下的不同记录必须显式解决。"""
    for key in left.keys() & right.keys():
        if left[key] != right[key]:
            raise ValueError(f"并行状态记录冲突：{key}")
    return left | right


class GlobalState(TypedDict):
    question: str
    token_budget: int
    tasks: NotRequired[list[Task]]
    evidence: Annotated[dict[str, Evidence], merge_records]
    reports: Annotated[dict[str, Report], merge_records]
    status: Literal["running", "limited", "completed"]
    final_answer: NotRequired[str]


class ResearchState(TypedDict):
    question: str
    task: Task
    queries: list[str]
    candidates: list[dict]
    evidence: dict[str, Evidence]
    notes: list[Note]
    gaps: list[str]
    tokens_used: int


class GenerationState(TypedDict):
    question: str
    evidence: dict[str, Evidence]
    reports: dict[str, Report]
    draft: str
    version: int
    review: NotRequired[Review]


def initial_state(question: str, *, token_budget: int) -> GlobalState:
    if not question.strip() or token_budget <= 0:
        raise ValueError("问题不能为空，Token 预算必须为正数")
    return GlobalState(
        question=question,
        token_budget=token_budget,
        evidence={},
        reports={},
        status="running",
    )


def index_evidence(rows: list[dict]) -> dict[str, Evidence]:
    """将检索结果中的稳定字段写入证据池，排除与查询有关的排名和分数。"""
    pool = {}
    for row in rows:
        source = [row[k] for k in ("doc_id", "chunk_id", "fingerprint")]
        if not all(isinstance(s, str) and s.strip() for s in source):
            raise ValueError("证据来源标识不能为空")
        key = json.dumps(source, ensure_ascii=False).encode()
        evidence_id = "E" + hashlib.sha256(key).hexdigest()[:16]
        record = {field: row[field] for field in Evidence.__required_keys__}
        if evidence_id in pool and pool[evidence_id] != record:
            raise ValueError(f"证据内容冲突：{evidence_id}")
        pool[evidence_id] = record
    return pool


def research_update(state: ResearchState) -> dict:
    """研究子图只向主图提交证据与报告，不传递局部候选和查询历史。"""
    for note in state["notes"]:
        ids = note["evidence_ids"]
        if not ids or not set(ids).issubset(state["evidence"]):
            raise ValueError("阅读笔记缺少可解析的证据")
    task = state["task"]
    key = f"{task['task_id']}:{task['round_id']}"
    report = Report(
        task=task,
        notes=state["notes"],
        gaps=state["gaps"],
        tokens_used=state["tokens_used"],
    )
    return {"evidence": state["evidence"], "reports": {key: report}}
