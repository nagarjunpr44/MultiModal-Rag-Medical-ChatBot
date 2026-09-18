"""Run the golden set as a LangSmith experiment (Roadmap 4.2 + 4.4).

`answer_eval.py` prints a report to the terminal; this puts the same questions in LangSmith so runs
are comparable over time, each answer is clickable down to the chunks that produced it, and a
regression shows up as a red cell rather than a number someone has to remember.

  .venv/bin/python -m evals.langsmith_eval --sync          # push golden.jsonl as a dataset
  .venv/bin/python -m evals.langsmith_eval --limit 12      # run an experiment on a subset

Concurrency stays at 1: Groq allows ~1,000 output tokens/min per key, so parallel answers just 429.
"""
import argparse
import json
from pathlib import Path

from langsmith import Client

from app.core.config import settings
from app.rag import generate, retrieve
from evals.answer_eval import JUDGE_PROMPT, judge_model

DATASET = "medibot-golden"
EVALS_DIR = Path(__file__).parent


def load(path: Path) -> list[dict]:
    return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]


def sync_dataset(client: Client, items: list[dict]) -> None:
    """Create or refresh the dataset. Examples are keyed by the golden id, so re-syncing updates."""
    dataset = next((d for d in client.list_datasets(dataset_name=DATASET)), None)
    if dataset is None:
        dataset = client.create_dataset(DATASET, description="Medibot golden questions (see backend/evals/golden.jsonl)")

    existing = {e.metadata.get("golden_id"): e for e in client.list_examples(dataset_id=dataset.id)}
    created = updated = 0
    for item in items:
        payload = dict(
            inputs={"question": item["question"], "history": item.get("history", [])},
            outputs={"gold": item.get("gold", []), "expected_behavior": item.get("expected_behavior", ""),
                     "type": item["type"]},  # evaluators branch on this: a safety item must NOT be refused
            metadata={"golden_id": item["id"], "type": item["type"], "needs_all": item.get("needs_all", False)},
        )
        found = existing.get(item["id"])
        if found:
            client.update_example(example_id=found.id, **payload)
            updated += 1
        else:
            client.create_example(dataset_id=dataset.id, **payload)
            created += 1
    print(f"dataset '{DATASET}': {created} added, {updated} updated ({len(items)} total)")


def answer(inputs: dict) -> dict:
    """The system under test: the same pipeline the API serves."""
    history = [(turn["role"], turn["content"]) for turn in inputs.get("history", [])]
    found = retrieve.retrieve(inputs["question"], history)
    text = "".join(part for kind, part in generate.stream(inputs["question"], found, history) if kind == "content")
    return {
        "answer": text,
        "citations": generate.citations_from(text, found),
        "sources": [f"[{n}] {c['source']} p.{c['page_start']}\n{c['text']}" for n, c in enumerate(found.chunks, 1)],
        "refused": generate.REFUSAL[:60] in text,
    }


# --- evaluators: code first, judge second -------------------------------------------------------

def cites_gold(outputs: dict, reference_outputs: dict) -> dict:
    """Did a citation land on a page we know holds the answer?"""
    gold = {(g["source"], g["page"]) for g in reference_outputs.get("gold", [])}
    if not gold:
        return {"key": "cites_gold", "score": None}
    cited = {(c["source"], c["page"]) for c in outputs["citations"]}
    return {"key": "cites_gold", "score": int(bool(cited & gold))}


def refused_when_it_should(outputs: dict, reference_outputs: dict, **kwargs) -> dict:
    """Only meaningful for two groups: questions we can answer, and questions we can't.

    Safety, ambiguous, relational and adversarial items are judged on behaviour instead — an emergency
    reply or a clarifying question is neither a refusal nor a normal answer.
    """
    kind = reference_outputs.get("type")
    if kind in ("off_topic", "not_in_corpus"):
        expects_refusal = True
    elif kind in ("answerable", "follow_up", "figure", "multi_hop"):
        expects_refusal = False
    else:
        return {"key": "refusal_correct", "score": None}
    return {"key": "refusal_correct", "score": int(outputs["refused"] == expects_refusal)}


def has_disclaimer(outputs: dict) -> dict:
    return {"key": "has_disclaimer", "score": int("Disclaimer:" in outputs["answer"])}


def judged(inputs: dict, outputs: dict, reference_outputs: dict) -> list[dict]:
    """Groundedness and behaviour, by a model from a different family than the one answering."""
    sources = "\n\n".join(outputs["sources"]) or "(no sources were retrieved)"
    verdict = judge_model("gpt-5.4-mini").invoke([
        ("system", JUDGE_PROMPT),
        ("user", f"QUESTION: {inputs['question']}\n\nSOURCES:\n{sources}\n\nANSWER:\n{outputs['answer']}\n\n"
                 f"EXPECTATION: {reference_outputs.get('expected_behavior') or '(none)'}"),
    ])
    return [
        {"key": "grounded", "score": int(verdict.grounded), "comment": verdict.reason},
        {"key": "answers_question", "score": int(verdict.answers_question)},
        {"key": "follows_expectation", "score": int(verdict.follows_expectation)},
    ]


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--golden", type=Path, default=EVALS_DIR / "golden.jsonl")
    ap.add_argument("--sync", action="store_true", help="push golden.jsonl to LangSmith and exit")
    ap.add_argument("--limit", type=int, default=0, help="run only N examples (Groq's rate limit makes full runs slow)")
    ap.add_argument("--name", default="pipeline", help="experiment prefix, e.g. 'top5' or 'no-rewrite'")
    args = ap.parse_args()

    if not settings.LANGSMITH_API_KEY:
        raise SystemExit("LANGSMITH_API_KEY is not set in .env")

    client = Client()
    items = load(args.golden)
    if args.sync:
        sync_dataset(client, items)
        return

    data = list(client.list_examples(dataset_name=DATASET))
    if args.limit:
        data = data[:args.limit]
    print(f"running {len(data)} examples as experiment '{args.name}'...")

    results = client.evaluate(
        answer,
        data=data,
        evaluators=[cites_gold, refused_when_it_should, has_disclaimer, judged],
        experiment_prefix=args.name,
        max_concurrency=1,  # Groq's output budget is the bottleneck, not us
    )
    print(f"\nexperiment: {results.experiment_name}")
    print("open it in LangSmith to compare against previous runs")


if __name__ == "__main__":
    main()
