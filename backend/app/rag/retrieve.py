"""Query side of the pipeline: rewrite → hybrid search → rerank → gate → select.

Each step is a plain function over a small dataclass, so Phase 6 can lift them into a graph unchanged.

Numbers below come from evals/results (golden set, 2026-09-17), not from guesswork.
"""
from dataclasses import dataclass, field
from functools import cache
from typing import Sequence

from langsmith import traceable
from sentence_transformers import CrossEncoder

from app.rag import index

CANDIDATE_POOL = 30  # what the reranker scores; a correct page is in this pool for 96% of questions
TOP_K = 5  # what reaches the LLM: top-5 holds a correct page for 94% of questions, top-3 only 83%
MIN_SCORE = -1.0  # calibrated: keeps 93% of answerable questions, refuses 90% of off-topic/not-in-corpus
MAX_PER_PAGE = 2  # don't spend the context budget on several chunks from the same page
MAX_FIGURES = 1  # figure captions are short; several would crowd out the prose that answers the question

@dataclass
class Retrieved:
    """What retrieval found, plus the query it actually searched for."""
    query: str  # rewritten for follow-ups; the original question is still what the LLM answers
    chunks: list[dict] = field(default_factory=list)  # payloads, best first
    scores: list[float] = field(default_factory=list)

    @property
    def is_relevant(self) -> bool:
        """False when nothing cleared the gate: the question is off-topic or simply not in the books."""
        return bool(self.scores) and self.scores[0] > MIN_SCORE


@cache
def reranker() -> CrossEncoder:
    return CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2", max_length=512)


def search_query(question: str, history: Sequence[tuple[str, str]] = ()) -> str:
    """Build the query to search with: the previous question carries the topic a follow-up leaves out.

    "How do I prevent them?" on its own retrieves nothing; prefixed with "What causes a bedsore?" it
    retrieves the right pages. Measured on the follow-up set (n=8):

        raw question only                  hit@3 50%
        previous question + question       hit@3 88%   <- this, no model, ~350 ms
        LLM rewrite with a small model     hit@3 75%   ~1,300 ms

    The enriched query is used for reranking too: scoring chunks against the bare pronoun question
    dropped it back to 50%.
    """
    previous = next((content for role, content in reversed(list(history)) if role == "user"), "")
    return f"{previous} {question}".strip()


def select(chunks: list[dict], scores: list[float]) -> tuple[list[dict], list[float]]:
    """Keep what cleared the gate, at most TOP_K, at most MAX_PER_PAGE chunks from any one page."""
    kept_chunks, kept_scores, per_page, figures = [], [], {}, 0
    for chunk, score in zip(chunks, scores):
        if score <= MIN_SCORE or len(kept_chunks) >= TOP_K:
            break  # scores are descending, so the first failure ends the list
        if chunk.get("chunk_type") == "figure":
            if figures >= MAX_FIGURES:
                continue
            figures += 1
        page_key = (chunk.get("source"), chunk.get("page_start"))
        if per_page.get(page_key, 0) >= MAX_PER_PAGE:
            continue
        per_page[page_key] = per_page.get(page_key, 0) + 1
        kept_chunks.append(chunk)
        kept_scores.append(float(score))
    return kept_chunks, kept_scores


# Traced as a retriever step so LangSmith shows the chunks, not just the timing. Without
# LANGSMITH_TRACING set this is a no-op, so it costs nothing until Phase 4 turns tracing on.
@traceable(run_type="retriever", name="search_and_rerank")
def run_query(query: str) -> Retrieved:
    """Search + rerank + gate for one exact query string.

    Split out from retrieve() so the Phase 6 graph can run it again with a different query without
    re-deriving anything.
    """
    candidates = index.search(query, limit=CANDIDATE_POOL, candidates=CANDIDATE_POOL // 2)
    if not candidates:
        return Retrieved(query=query)

    # Cross-encoder reads query and chunk together, which ranks far better than embedding distance alone
    scores = reranker().predict([[query, point.payload["text"]] for point in candidates], show_progress_bar=False)
    ranked = sorted(zip(scores, candidates), key=lambda pair: pair[0], reverse=True)

    chunks, kept_scores = select([point.payload for _, point in ranked], [score for score, _ in ranked])
    return Retrieved(query=query, chunks=chunks, scores=kept_scores)


def retrieve(question: str, history: Sequence[tuple[str, str]] = ()) -> Retrieved:
    """One-shot retrieval: build the query from the conversation, then search once."""
    return run_query(search_query(question, history))
