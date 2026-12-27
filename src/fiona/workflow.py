"""研究与生成子图，以及按需重新规划的主图。"""

from time import monotonic
from typing import NotRequired

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from fiona.agents import Limited, Session
from fiona.citations import MissingSource, cited_ids, resolve
from fiona.deepseek import chat
from fiona.state import (
    GenerationState,
    GlobalState,
    ResearchState,
    index_evidence,
    initial_state,
    merge_records,
    research_update,
)


class ReadingState(ResearchState):
    action: dict
    navigation: list
    history: list
    step: int


class AnswerState(GenerationState):
    revisions_left: int
    citations: NotRequired[list]


class State(GlobalState):
    round_id: int
    generation: NotRequired[dict]
    citations: NotRequired[list]
    reason: NotRequired[str]


def research_graph(library, session, steps):
    def tool(s):
        action = s["action"]
        name = action["action"]
        target = action["target"]
        doc = action.get("doc_id")
        queries = s["queries"]
        history = s["history"]
        signature = (name, doc or "", target, action.get("offset", 0), action.get("k"))
        session.event(tool=name, task=s["task"]["task_id"], target=target, doc_id=doc)
        navigation = []
        rows = []
        if signature in history:
            navigation = ["已执行相同操作，请换一种查证方式或结束"]
        elif name == "search" and target:
            result = library.search(s["question"], target, action["k"])
            rows = result["results"]
            queries = queries + [target]
            session.event(
                plan=result["plan"], hits=len(rows), task=s["task"]["task_id"]
            )
        elif (
            name != "search"
            and doc
            and doc in {e["doc_id"] for e in s["evidence"].values()}
        ):
            rows, navigation = library.read(name, doc, target, action["offset"])
        else:
            navigation = ["工具参数无效，文献必须来自当前检索结果"]
        pool = merge_records(s["evidence"], index_evidence(rows))
        return {
            "evidence": pool,
            "queries": queries,
            "candidates": rows,
            "navigation": navigation,
            "history": history + [signature],
            "step": s["step"] + 1,
        }

    def read(s):
        if not s["evidence"] and s["step"] >= steps:
            return {"action": {"action": "finish"}, "gaps": ["未检索到匹配的论文片段"]}
        current = index_evidence(s["candidates"])
        # 分支内缩短模型需要抄写的编号，笔记写回前恢复全局键。
        aliases = {
            f"R{i}": key for i, key in enumerate(s["evidence"], 1) if key in current
        }
        task = s["task"]
        data = {
            "question": s["question"],
            "objective": task["objective"],
            "queries": s["queries"],
            "evidence": {label: current[key] for label, key in aliases.items()},
            "navigation": s["navigation"],
            "notes": [note["text"] for note in s["notes"]],
            "documents": sorted({e["doc_id"] for e in s["evidence"].values()}),
            "history": s["history"],
            "remaining_tools": steps - s["step"],
            "retrieval_status": "有候选"
            if s["evidence"]
            else "检索为空，可换关键词重试或结束",
        }
        try:
            output, used = session.ask(
                "research",
                data,
                task_id=task["task_id"],
                allowance=task["token_budget"] - s["tokens_used"],
            )
        except Limited as error:
            return {"action": {"action": "finish"}, "gaps": s["gaps"] + [str(error)]}
        notes = s["notes"].copy()
        gaps = output.gaps.copy()
        if not s["evidence"] and output.action == "finish":
            gaps.append("未检索到匹配的论文片段")
        for note in output.notes:
            if set(note.evidence_ids).issubset(aliases):
                record = {
                    "text": note.text,
                    "evidence_ids": [aliases[key] for key in note.evidence_ids],
                }
                if record not in notes:
                    notes.append(record)
            else:
                gaps.append("笔记引用了未知证据，已排除该笔记")
        action = output.model_dump(exclude={"notes", "gaps"})
        if s["step"] >= steps and output.action != "finish":
            action = {"action": "finish"}
            gaps.append("已达到阅读工具调用上限")
        return {
            "action": action,
            "notes": notes,
            "gaps": gaps,
            "tokens_used": s["tokens_used"] + used,
        }

    graph = StateGraph(ReadingState)
    graph.add_node("tool", tool)
    graph.add_node("read", read)
    graph.add_edge(START, "tool")
    graph.add_edge("tool", "read")
    graph.add_conditional_edges(
        "read", lambda s: END if s["action"]["action"] == "finish" else "tool"
    )
    return graph.compile()


def generation_graph(session):
    def write(s):
        aliases = {key: f"S{i}" for i, key in enumerate(s["evidence"], 1)}
        lookup = {label: key for key, label in aliases.items()}
        reports = {}
        for name, report in s["reports"].items():
            notes = [
                {
                    "text": n["text"],
                    "evidence_ids": [aliases[key] for key in n["evidence_ids"]],
                }
                for n in report["notes"]
            ]
            reports[name] = {**report, "notes": notes}
        previous = s["draft"]
        for key, label in aliases.items():
            previous = previous.replace(f"[{key}]", f"[{label}]")
        draft, _ = session.ask(
            "analyst",
            {
                "question": s["question"],
                "reports": reports,
                "evidence": {
                    label: s["evidence"][key] for label, key in lookup.items()
                },
                "previous": previous,
                "feedback": s.get("review"),
            },
        )
        paragraphs = []
        for item in draft.paragraphs:
            sources = "".join(
                f"[{lookup.get(label, 'INVALID')}]"
                for label in dict.fromkeys(item.evidence_ids)
            )
            paragraphs.append(item.text + sources)
        return {
            "draft": "\n\n".join(paragraphs),
            "version": s["version"] + 1,
            "revisions_left": s["revisions_left"] - 1
            if s["draft"]
            else s["revisions_left"],
        }

    def review(s):
        try:
            cited_ids(s["draft"], s["evidence"])
        except ValueError as error:
            verdict = {"decision": "REVISE", "reason": str(error)}
        else:
            output, _ = session.ask(
                "reviewer",
                {
                    "question": s["question"],
                    "answer": s["draft"],
                    "evidence": s["evidence"],
                    "reports": s["reports"],
                },
            )
            verdict = output.model_dump()
        session.event(version=s["version"], **verdict)
        return {"review": dict(version=s["version"], **verdict)}

    def route(s):
        if s["review"]["decision"] == "REVISE" and s["revisions_left"] > 0:
            return "write"
        return END

    graph = StateGraph(AnswerState)
    graph.add_node("write", write)
    graph.add_node("review", review)
    graph.add_edge(START, "write")
    graph.add_edge("write", "review")
    graph.add_conditional_edges("review", route)
    return graph.compile()


def build_graph(library, session, *, steps, rounds, revisions):
    research = research_graph(library, session, steps)
    generation = generation_graph(session)

    def plan(s):
        try:
            return allocate(s)
        except Limited as error:
            return {"status": "limited", "reason": str(error)}

    def allocate(s):
        version = s["round_id"] + 1
        feedback = s.get("generation", {}).get("review", {})
        if feedback.get("decision") == "NEED_EVIDENCE":
            query = feedback["reason"]
            tasks = [{"query": query, "objective": query, "k": 10, "weight": 1}]
        else:
            summary = {
                key: {
                    "objective": r["task"]["objective"],
                    "gaps": r["gaps"],
                    "notes": len(r["notes"]),
                }
                for key, r in s["reports"].items()
            }
            output, _ = session.ask(
                "planner",
                {"question": s["question"], "progress": summary, "feedback": feedback},
            )
            tasks = [task.model_dump() for task in output.tasks]
        total = sum(t["weight"] for t in tasks)
        for i, task in enumerate(tasks, 1):
            task.update(
                task_id=f"T{i}",
                round_id=version,
                token_budget=session.remaining * task["weight"] // (2 * total),
            )
        session.event(round_id=version, tasks=tasks)
        return {"tasks": tasks, "round_id": version}

    def dispatch(s):
        if s["status"] == "limited":
            return END
        return [
            Send(
                "research",
                {
                    "question": s["question"],
                    "task": task,
                    "step": 0,
                    "action": {
                        "action": "search",
                        "target": task["query"],
                        "k": task["k"],
                    },
                    "queries": [],
                    "candidates": [],
                    "evidence": {},
                    "history": [],
                    "navigation": [],
                    "notes": [],
                    "gaps": [],
                    "tokens_used": 0,
                },
            )
            for task in s["tasks"]
        ]

    def work(branch):
        result = research.invoke(branch, {"recursion_limit": 2 * steps + 4})
        selected = {eid for note in result["notes"] for eid in note["evidence_ids"]}
        result["evidence"] = {eid: result["evidence"][eid] for eid in sorted(selected)}
        return research_update(result)

    def generate(s):
        try:
            return evaluate(s)
        except (Limited, MissingSource) as error:
            return {"status": "limited", "reason": str(error)}

    def evaluate(s):
        old = s.get("generation", {})
        if not s["evidence"]:
            gaps = [gap for report in s["reports"].values() for gap in report["gaps"]]
            return {
                "status": "limited",
                "reason": "；".join(gaps) or "没有可引用的证据",
            }
        if old and not (s["evidence"].keys() - set(old["ids"])):
            return {
                "status": "limited",
                "reason": "补查未增加证据。" + old["review"]["reason"],
            }
        state = {
            "question": s["question"],
            "reports": s["reports"],
            "evidence": s["evidence"],
            "draft": old.get("draft", ""),
            "version": old.get("version", 0),
            "revisions_left": old.get("revisions_left", revisions),
        }
        if old:
            state["review"] = old["review"]
            if state["revisions_left"] <= 0:
                return {"status": "limited", "reason": old["review"]["reason"]}
        out = generation.invoke(state, {"recursion_limit": 2 * revisions + 6})
        record = {k: out[k] for k in ("draft", "version", "review", "revisions_left")}
        record["ids"] = sorted(s["evidence"])
        verdict = out["review"]
        if verdict["decision"] == "PASS" and verdict["version"] == out["version"]:
            answer, citations = resolve(out["draft"], s["evidence"], library)
            return {
                "status": "completed",
                "final_answer": answer,
                "citations": citations,
                "generation": record,
            }
        if (
            verdict["decision"] == "REVISE"
            or s["round_id"] >= rounds
            or out["revisions_left"] <= 0
        ):
            return {
                "status": "limited",
                "reason": verdict["reason"],
                "generation": record,
            }
        return {"generation": record}

    graph = StateGraph(State)
    graph.add_node("schedule", plan)
    graph.add_node("research", work, input_schema=ReadingState)
    graph.add_node("generate", generate)
    graph.add_edge(START, "schedule")
    graph.add_conditional_edges("schedule", dispatch)
    graph.add_edge("research", "generate")
    graph.add_conditional_edges(
        "generate", lambda s: "schedule" if s["status"] == "running" else END
    )
    return graph.compile()


def ask(
    question, library, *, model=chat, budget=240000, steps=5, rounds=3, revisions=2
):
    start = monotonic()
    if min(steps, rounds) < 1 or revisions < 0:
        raise ValueError("轮次、工具调用次数必须为正数，修订次数不能为负")
    session = Session(budget, model)
    app = build_graph(library, session, steps=steps, rounds=rounds, revisions=revisions)
    state = dict(initial_state(question, token_budget=budget), round_id=0)
    try:
        state = app.invoke(
            state, {"recursion_limit": 3 * rounds + 5, "max_concurrency": 4}
        )
    except Limited as error:
        state.update(status="limited", reason=str(error))
    return {
        "question": question,
        "status": state["status"],
        "answer": state.get("final_answer"),
        "citations": state.get("citations", []),
        "reason": state.get("reason"),
        "reports": state["reports"],
        "trace": session.trace,
        "tokens_used": budget - session.remaining,
        "seconds": round(monotonic() - start, 3),
    }
