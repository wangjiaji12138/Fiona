"""研究与生成子图，以及按需重新规划的主图。"""

from time import monotonic
from typing import NotRequired

from langgraph.graph import END, START, StateGraph
from langgraph.types import Send

from fiona.agents import (
    AnalystAgent, Limited, PlannerAgent, ResearchAgent, ReviewerAgent, Session,
)
from fiona.citations import MissingSource, resolve
from fiona.deepseek import chat
from fiona.state import (
    GenerationState,
    GlobalState,
    ResearchState,
    initial_state,
    research_update,
)


class ReadingState(ResearchState):
    action: dict
    navigation: list
    history: list
    step: int


class State(GlobalState):
    round_id: int
    generation: NotRequired[dict]
    citations: NotRequired[list]
    reason: NotRequired[str]


def research_graph(library, session, steps):
    reader = ResearchAgent(session, library)

    graph = StateGraph(ReadingState)
    graph.add_node("tool", reader.tool)
    graph.add_node("read", lambda s: reader.read(s, steps))
    graph.add_edge(START, "tool")
    graph.add_edge("tool", "read")
    graph.add_conditional_edges(
        "read", lambda s: END if s["action"]["action"] == "finish" else "tool"
    )
    return graph.compile()


def generation_graph(session, rounds):
    analyst = AnalystAgent(session)
    reviewer = ReviewerAgent(session)

    def route(s):
        if s["review"]["decision"] == "REVISE" and s["version"] < rounds:
            return "write"
        return END

    graph = StateGraph(GenerationState)
    graph.add_node("write", analyst.write)
    graph.add_node("review", reviewer.review)
    graph.add_edge(START, "write")
    graph.add_edge("write", "review")
    graph.add_conditional_edges("review", route)
    return graph.compile()


def build_graph(library, session, *, steps, rounds, revisions):
    research = research_graph(library, session, steps)
    rounds = min(rounds, revisions + 1, 3)
    generation = generation_graph(session, rounds)
    planner = PlannerAgent(session)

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
            tasks = planner.plan(s, feedback)
        total = sum(t["weight"] for t in tasks)
        for i, task in enumerate(tasks, 1):
            task.update(
                task_id=f"T{i}",
                round_id=version,
                token_budget=session.remaining * task["weight"] // (2 * total),
            )
            task_key = f"{task['task_id']}:{version}"
            session.context.publish(f"plan:{task_key}", "plan", task, task_key)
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
        update = research_update(result)
        for key, report in update["reports"].items():
            session.context.publish(f"report:{key}", "report", report, key)
        return update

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
        }
        if old:
            state["review"] = old["review"]
        out = generation.invoke(state, {"recursion_limit": 2 * rounds + 4})
        record = {k: out[k] for k in ("draft", "version", "review")}
        record["ids"] = sorted(out["evidence"])
        verdict = out["review"]
        if verdict["decision"] == "PASS" and verdict["version"] == out["version"]:
            answer, citations = resolve(out["draft"], out["evidence"], library)
            return {
                "status": "completed",
                "final_answer": answer,
                "citations": citations,
                "generation": record,
            }
        if verdict["decision"] == "REVISE" or out["version"] >= rounds:
            return {
                "status": "limited",
                "reason": verdict["reason"],
                "generation": record,
            }
        return {"generation": record, "evidence": out["evidence"]}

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
