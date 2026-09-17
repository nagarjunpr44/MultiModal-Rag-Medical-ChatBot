"""Draft golden-set questions from random PDF pages, for human review (Roadmap Phase 0.1).

Writes evals/golden_draft.jsonl (overwritten on every run). Review workflow:
  1. Open the cited page in the PDF and check the question, answer and quote.
  2. quote_verified=false means the quote isn't on the page verbatim: check it for hallucination first.
  3. Reword questions with a high word_overlap (> ~0.8). Questions that reuse the page's exact
     vocabulary make BM25 look better than it will on real user questions.
  4. Copy good lines into evals/golden.jsonl (the curated, committed set) and give them a stable id.

Run from backend/:  .venv/bin/python -m evals.draft_golden --per-doc 30
"""
import argparse
import json
import random
import re
from pathlib import Path

import pymupdf
from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field

from app.core.config import settings

EVALS_DIR = Path(__file__).parent
MIN_CHARS = 1500  # shorter pages are chapter openers, figure-only pages or blanks
EDGE = 0.05  # skip the first/last 5% of pages: front matter, index, references
MAX_DIGIT_RATIO = 0.08  # index and reference pages are dense with page numbers


class Draft(BaseModel):
    # Every field is required: OpenAI's strict structured output rejects optional fields
    skip: bool = Field(description="True if the page has no substantive medical content (index, references, review questions, credits).")
    first_question: str = Field(description="Follow-up drafts only: the opening question of the conversation. Empty string otherwise.")
    first_answer: str = Field(description="Follow-up drafts only: a 1-2 sentence answer to first_question. Empty string otherwise.")
    question: str = Field(description="The evaluation question.")
    answer: str = Field(description="A 1-3 sentence answer that uses only this page.")
    supporting_quote: str = Field(description="One sentence copied verbatim from the page that supports the answer.")


ANSWERABLE = """You write evaluation questions for a medical question-answering assistant.
Write ONE question that this page answers, phrased the way a patient, student or clinician would really ask it,
in their own everyday words. Do not copy distinctive phrases from the page. Do not ask about figures, tables,
chapter titles or page layout. The answer must come from this page, not general knowledge.
Leave first_question and first_answer as empty strings."""

FOLLOW_UP = """You write evaluation conversations for a medical question-answering assistant.
Write a two-turn conversation grounded in this page. first_question introduces the topic. question is a follow-up
that only makes sense after the first turn (it refers back with words like "it", "that" or "this condition")
and is answered on this page. Phrase both the way a patient or student would, in everyday words."""


def candidate_pages(pdf_path: Path) -> list[tuple[int, str]]:
    """(1-indexed page number, text) for pages with enough prose to ask about."""
    doc = pymupdf.open(pdf_path)
    n = len(doc)
    pages = []
    for i in range(int(n * EDGE), int(n * (1 - EDGE))):
        text = doc[i].get_text()
        digit_ratio = sum(ch.isdigit() for ch in text) / max(len(text), 1)
        if len(text) >= MIN_CHARS and digit_ratio <= MAX_DIGIT_RATIO:
            pages.append((i + 1, text))  # 1-indexed: matches PDF viewers and the app's citations
    return pages


def normalize(text: str) -> str:
    """Lowercase alphanumeric words only, so the quote check ignores punctuation and line wrapping."""
    text = re.sub(r"-\s*\n\s*", "", text)  # re-join words hyphenated across line breaks
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def word_overlap(question: str, page: str) -> float:
    """Share of the question's longer words that also appear on the page (1.0 = all vocabulary copied)."""
    words = set(re.findall(r"[a-z]{5,}", question.lower()))
    page_words = set(re.findall(r"[a-z]{5,}", page.lower()))
    return round(len(words & page_words) / max(len(words), 1), 2)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--per-doc", type=int, default=30, help="pages sampled per PDF")
    ap.add_argument("--follow-up-every", type=int, default=6, help="every Nth sampled page becomes a follow-up conversation")
    ap.add_argument("--model", default="gpt-5.4-mini")
    ap.add_argument("--seed", type=int, default=42, help="fixed seed: the same pages are sampled on every run")
    args = ap.parse_args()

    # Sample pages from every PDF in the raw documents dir
    rng = random.Random(args.seed)
    jobs = []  # (pdf filename, page number, page text, draft type)
    for pdf in sorted(settings.raw_dir.glob("*.pdf")):
        pages = candidate_pages(pdf)
        for j, (page_no, text) in enumerate(rng.sample(pages, min(args.per_doc, len(pages)))):
            kind = "follow_up" if j % args.follow_up_every == args.follow_up_every - 1 else "answerable"
            jobs.append((pdf.name, page_no, text, kind))
    print(f"Drafting {len(jobs)} items with {args.model}...")

    # One structured-output call per page, 8 in parallel
    llm = ChatOpenAI(model=args.model, api_key=settings.OPENAI_API_KEY, reasoning_effort="low").with_structured_output(Draft)
    prompts = [
        [("system", FOLLOW_UP if kind == "follow_up" else ANSWERABLE), ("user", f"Page text:\n\n{text}")]
        for _, _, text, kind in jobs
    ]
    results = llm.batch(prompts, config={"max_concurrency": 8}, return_exceptions=True)

    kept, skipped, failed = [], 0, 0
    for (source, page_no, text, kind), draft in zip(jobs, results):
        if isinstance(draft, Exception):
            failed += 1
            print(f"  failed {source} p.{page_no}: {draft}")
            continue
        if draft.skip:  # the LLM judged the page not worth asking about
            skipped += 1
            continue
        kept.append({
            "id": f"draft-{Path(source).stem}-p{page_no}",
            "type": kind,
            "question": draft.question,
            # Follow-ups carry their earlier turn, in the role/content shape the chat API stores
            "history": [
                {"role": "user", "content": draft.first_question},
                {"role": "assistant", "content": draft.first_answer},
            ] if kind == "follow_up" else [],
            "gold": [{"source": source, "page": page_no}],
            "reference_answer": draft.answer,
            "supporting_quote": draft.supporting_quote,
            "quote_verified": normalize(draft.supporting_quote) in normalize(text),  # False: check for hallucination
            "word_overlap": word_overlap(draft.question, text),
        })

    out = EVALS_DIR / "golden_draft.jsonl"
    out.write_text("".join(json.dumps(r) + "\n" for r in kept))
    unverified = sum(not r["quote_verified"] for r in kept)
    print(f"Wrote {len(kept)} drafts to {out} ({skipped} pages skipped, {failed} failed, {unverified} quotes not found verbatim)")


if __name__ == "__main__":
    main()
