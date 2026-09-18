"""Phase 6 experiment: retrieval as a small LangGraph that retries a weak search. NOT SHIPPED.

    VERDICT (2026-09-18, golden v2, run `python -m evals.experiments.agentic_retry`):

        pipeline   answered 67/71 (94%)  correct page sent 85%  refused off-topic 9/10
        graph      answered 67/71 (94%)  correct page sent 85%  refused off-topic 8/10

    No gain, and one off-topic question slipped through: the broadened keyword query finds something
    plausible for "who won the 2022 world cup" and clears the gate. The app keeps one-shot retrieval.

    Kept as a runnable experiment because the question comes up constantly ("should this be agentic?")
    and the answer here is measured rather than argued. Re-run it after any retrieval change: if a
    future corpus makes retrieval miss more, the retry may start paying for itself.

Why a weak search might deserve a second attempt:

The straight pipeline searches once and refuses when nothing clears the gate. That is right for
"who won the world cup", and wrong for a real medical question phrased in a way the books don't use.
This graph adds exactly one thing: when the gate fails, try a keyword-only version of the query once
more before giving up.

    search ──► grade ──┬── good enough ──────────────► done
                       ├── weak, first try ──► broaden ──► search (once)
                       └── weak, already retried ────────► done (the app then refuses)

Deliberately a fixed workflow, not an autonomous agent: every path is visible, the loop can run at
most twice, and no extra LLM call is involved. Whether it earns its place is an eval question —
see the Log entry for Phase 6.
"""
import re
from typing import Sequence, TypedDict

from langgraph.graph import END, START, StateGraph

from app.rag.retrieve import Retrieved, run_query, search_query

MAX_ATTEMPTS = 2

# Question scaffolding carries no meaning for search; the terms around it do.
QUESTION_WORDS = re.compile(
    r"\b(what|which|who|whom|whose|when|where|why|how|is|are|was|were|do|does|did|can|could|should|would"
    r"|the|a|an|of|for|in|on|to|me|my|i|you|your|about|tell|explain|describe|please)\b",
    re.I)


class State(TypedDict):
    question: str
    history: list
    query: str
    attempt: int
    found: Retrieved


def search(state: State) -> State:
    return {**state, "found": run_query(state["query"]), "attempt": state["attempt"] + 1}


def grade(state: State) -> str:
    """The reranker's own score is the grader: no LLM, already calibrated, already trusted by the gate."""
    if state["found"].is_relevant:
        return "done"
    return "broaden" if state["attempt"] < MAX_ATTEMPTS else "done"


def broaden(state: State) -> State:
    """Strip the question down to its content words and search for those instead.

    "How long does recovery take after arthroscopic surgery?" -> "long recovery take after arthroscopic
    surgery". Cheap, deterministic, and it often matches textbook phrasing that the full sentence misses.
    """
    keywords = QUESTION_WORDS.sub(" ", state["query"])
    keywords = " ".join(keywords.split())
    return {**state, "query": keywords or state["query"]}


def _build():
    graph = StateGraph(State)
    graph.add_node("search", search)
    graph.add_node("broaden", broaden)
    graph.add_edge(START, "search")
    graph.add_conditional_edges("search", grade, {"broaden": "broaden", "done": END})
    graph.add_edge("broaden", "search")
    return graph.compile()


_graph = _build()


def find(question: str, history: Sequence[tuple[str, str]] = ()) -> Retrieved:
    """Drop-in replacement for retrieve.retrieve() that retries once with a broadened query."""
    state = _graph.invoke({
        "question": question,
        "history": list(history),
        "query": search_query(question, history),
        "attempt": 0,
        "found": Retrieved(query=""),
    })
    return state["found"]


if __name__ == "__main__":
    # The comparison that produced the verdict above. Run from backend/.
    import json
    import time

    from app.rag import retrieve

    items = [json.loads(line) for line in open("evals/golden.jsonl") if line.strip()]
    graded = [i for i in items if i["type"] in ("answerable", "follow_up", "figure", "multi_hop")]
    negatives = [i for i in items if i["type"] in ("off_topic", "not_in_corpus")]

    for name, fn in [("one-shot", retrieve.retrieve), ("graph", find)]:
        started, answered, correct, refused = time.time(), 0, 0, 0
        for item in graded:
            history = [(turn["role"], turn["content"]) for turn in item.get("history", [])]
            found = fn(item["question"], history)
            if found.is_relevant:
                answered += 1
                gold = {(g["source"], g["page"]) for g in item["gold"]}
                pages = {(c["source"], page) for c in found.chunks
                         for page in range(c["page_start"], (c.get("page_end") or c["page_start"]) + 1)}
                correct += bool(pages & gold)
        for item in negatives:
            refused += not fn(item["question"], []).is_relevant
        n = len(graded)
        print(f"{name:<9} answered {answered}/{n} ({answered / n:.0%})  correct page {correct / n:.0%}  "
              f"refused off-topic {refused}/{len(negatives)}  {time.time() - started:.0f}s")
