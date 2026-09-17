"""Query side of the pipeline: rewrite → hybrid search → rerank → gate → select.

Each step is a plain function over a small dataclass, so Phase 6 can lift them into a graph unchanged.

Numbers below come from evals/results (golden set, 2026-09-17), not from guesswork.
"""
from dataclasses import dataclass, field
from functools import cache
from typing import Sequence

from sentence_transformers import CrossEncoder

from app.rag import index
from app.rag.llm import REWRITE_MODEL, chat_model

CANDIDATE_POOL = 30  # what the reranker scores; a correct page is in this pool for 96% of questions
TOP_K = 5  # what reaches the LLM: top-5 holds a correct page for 94% of questions, top-3 only 83%
MIN_SCORE = -1.0  # calibrated: keeps 93% of answerable questions, refuses 90% of off-topic/not-in-corpus
MAX_PER_PAGE = 2  # don't spend the context budget on several chunks from the same page

REWRITE_PROMPT = """Rewrite the user's latest message as a standalone medical search query.

Resolve pronouns and references ("it", "that condition", "the second one") using the conversation.
Keep the user's clinical terms. Reply with the query only, no explanation, no quotes."""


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


def rewrite(question: str, history: Sequence[tuple[str, str]] = ()) -> str:
    """Turn a follow-up into a searchable query. Without history there is nothing to resolve."""
    if not history:
        return question
    recent = "\n".join(f"{role}: {content}" for role, content in history[-4:])
    reply = chat_model(REWRITE_MODEL, max_tokens=120).invoke(
        [("system", REWRITE_PROMPT), ("user", f"Conversation:\n{recent}\n\nLatest message: {question}")]
    )
    rewritten = (reply.content or "").strip()
    return rewritten or question  # a failed rewrite must never lose the question


def select(chunks: list[dict], scores: list[float]) -> tuple[list[dict], list[float]]:
    """Keep what cleared the gate, at most TOP_K, at most MAX_PER_PAGE chunks from any one page."""
    kept_chunks, kept_scores, per_page = [], [], {}
    for chunk, score in zip(chunks, scores):
        if score <= MIN_SCORE or len(kept_chunks) >= TOP_K:
            break  # scores are descending, so the first failure ends the list
        page_key = (chunk.get("source"), chunk.get("page_start"))
        if per_page.get(page_key, 0) >= MAX_PER_PAGE:
            continue
        per_page[page_key] = per_page.get(page_key, 0) + 1
        kept_chunks.append(chunk)
        kept_scores.append(float(score))
    return kept_chunks, kept_scores


def retrieve(question: str, history: Sequence[tuple[str, str]] = ()) -> Retrieved:
    """Full query pipeline. Returns empty chunks when nothing is relevant enough to answer from."""
    query = rewrite(question, history)
    candidates = index.search(query, limit=CANDIDATE_POOL, candidates=CANDIDATE_POOL // 2)
    if not candidates:
        return Retrieved(query=query)

    # Cross-encoder reads query and chunk together, which ranks far better than embedding distance alone
    scores = reranker().predict([[query, point.payload["text"]] for point in candidates])
    ranked = sorted(zip(scores, candidates), key=lambda pair: pair[0], reverse=True)

    chunks, kept_scores = select([point.payload for _, point in ranked], [score for score, _ in ranked])
    return Retrieved(query=query, chunks=chunks, scores=kept_scores)
