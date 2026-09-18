"""Draft figure questions for the golden set (Roadmap 3.6), for human review.

These decide whether indexing figures by their caption alone is enough, or whether a vision model
has to describe all 723 of them. To keep that test honest the drafted question must NOT reuse the
caption's wording — otherwise we would only be proving that a caption matches itself.

Run from backend/:  .venv/bin/python -m evals.draft_figure_questions --count 15
"""
import argparse
import json
import random
import re

from langchain_openai import ChatOpenAI
from pydantic import BaseModel, Field
from qdrant_client import models

from app.core.config import settings
from app.rag import index
from evals.draft_golden import word_overlap

PROMPT = """You write evaluation questions for a medical assistant that can show textbook figures.

Given a figure's caption, write ONE question a student or patient would ask that this figure answers.

Hard rules:
- Ask about the subject, the way someone who has NOT seen the caption would ask.
- Do NOT reuse the caption's distinctive wording, and never mention figure numbers.
- The question must be answerable by looking at this figure."""


class FigureQuestion(BaseModel):
    question: str = Field(description="The question a user would ask.")
    skip: bool = Field(description="True if the caption is too vague to build a fair question from.")


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--count", type=int, default=15)
    ap.add_argument("--model", default="gpt-5.4-mini")
    ap.add_argument("--seed", type=int, default=7)
    args = ap.parse_args()

    # Pull every indexed figure, then sample: captions are short, so this is cheap
    figures, offset = [], None
    while True:
        points, offset = index.client().scroll(
            index.COLLECTION,
            scroll_filter=models.Filter(must=[models.FieldCondition(key="chunk_type", match=models.MatchValue(value="figure"))]),
            limit=500, offset=offset, with_payload=True,
        )
        figures += [p.payload for p in points]
        if offset is None:
            break
    print(f"{len(figures)} figures indexed; sampling {args.count}")

    sample = random.Random(args.seed).sample(figures, min(args.count, len(figures)))
    llm = ChatOpenAI(model=args.model, api_key=settings.OPENAI_API_KEY, reasoning_effort="low").with_structured_output(FigureQuestion)
    drafts = llm.batch([[("system", PROMPT), ("user", f"Caption: {f['text']}")] for f in sample],
                       config={"max_concurrency": 8}, return_exceptions=True)

    kept = []
    for figure, draft in zip(sample, drafts):
        if isinstance(draft, Exception) or draft.skip:
            continue
        kept.append({
            "id": f"fig-{figure['image'][:8]}",
            "type": "figure",
            "question": draft.question,
            "history": [],
            "gold": [{"source": figure["source"], "page": figure["page_start"]}],
            "caption": figure["text"],
            # high overlap means the question echoes the caption, which would flatter caption-only indexing
            "word_overlap": word_overlap(draft.question, figure["text"]),
        })

    path = settings.DATA_DIR.parent / "evals" / "figure_draft.jsonl"
    path.write_text("".join(json.dumps(k) + "\n" for k in kept))
    print(f"wrote {len(kept)} drafts to {path}")
    for k in kept:
        print(f"  overlap {k['word_overlap']:.2f}  {k['question']}\n      caption: {k['caption'][:90]}")


if __name__ == "__main__":
    main()
