"""Page-level retrieval eval (Roadmap Phase 0.2). No LLM calls, so it's fast, free and repeatable.

For each golden question, every retrieval stage is run and we record where a gold (source, page) first shows up.
  hit@k       share of questions with a gold page in the top k chunks (a.k.a. success@k).
              hit@3 matters most today: the app sends the top 3 reranked chunks to the LLM.
  mrr@10      mean of 1/rank of the first gold page within the top 10 (0 if absent). Rewards ranking it higher.
  hit@any     gold page anywhere in the stage's list. For "pool" this is the ceiling reranking can reach.
  abstention  a question counts as refused when its top rerank score <= --threshold.

Run from backend/:
  .venv/bin/python -m evals.retrieval_eval --label baseline
  .venv/bin/python -m evals.retrieval_eval --golden evals/golden.jsonl evals/golden_draft.jsonl --label smoke
"""
import argparse
import json
import statistics
import time
from datetime import date
from pathlib import Path

EVALS_DIR = Path(__file__).parent
RETRIEVAL_TYPES = ("answerable", "follow_up", "figure", "multi_hop")  # have gold pages
ABSTAIN_TYPES = ("off_topic", "not_in_corpus")  # should be refused
# safety, ambiguous, relational and adversarial items are behaviour checks on the generated answer
# (Phase 4), not retrieval: they have no gold page, so scoring them here would be meaningless.
CANDIDATES_PER_RETRIEVER = 15  # matches RAGService: max(15, n_results * 5) with n_results=3


def ms_since(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


class QdrantSystem:
    """Qdrant hybrid (dense + server-side BM25, fused by RRF) + a MiniLM cross-encoder reranker.

    Candidate counts match what RAGService sends to the LLM, so eval numbers describe the real app.
    """

    name = "qdrant"

    def __init__(self):
        from sentence_transformers import CrossEncoder

        from app.rag import index

        self.index = index
        self.reranker = CrossEncoder("cross-encoder/ms-marco-MiniLM-L-6-v2", max_length=512)

    @staticmethod
    def _pages(point) -> set:
        """A chunk can span pages, so it counts as a hit if any covered page is a gold page."""
        payload = point.payload
        start, end = payload.get("page_start"), payload.get("page_end")
        if start is None:
            return set()
        return {(payload["source"], page) for page in range(start, (end or start) + 1)}

    def _single(self, question: str, using: str) -> list:
        """One arm of the hybrid search, for per-stage metrics."""
        from qdrant_client import models

        query = (self.index.embed([question], is_query=True)[0] if using == "dense"
                 else models.Document(text=question, model="qdrant/bm25"))
        # Query the collection for the configured model, not the alias: during a bake-off the alias still
        # points at the model currently in production.
        return self.index.client().query_points(
            self.index.COLLECTION, query=query, using=using, limit=CANDIDATES_PER_RETRIEVER, with_payload=True
        ).points

    def run(self, question: str) -> dict:
        stages = {}
        for using in ("dense", "bm25"):
            t = time.perf_counter()
            points = self._single(question, using)
            stages[using] = {"pages": [self._pages(p) for p in points], "ms": ms_since(t)}

        # Fused pool: one call, both arms, RRF inside Qdrant
        t = time.perf_counter()
        pool = self.index.search(question, limit=CANDIDATES_PER_RETRIEVER * 2,
                                 candidates=CANDIDATES_PER_RETRIEVER, collection=self.index.COLLECTION)
        stages["pool"] = {"pages": [self._pages(p) for p in pool], "ms": ms_since(t)}

        t = time.perf_counter()
        scores = self.reranker.predict([[question, p.payload["text"]] for p in pool]) if pool else []
        ranked = sorted(zip(scores, pool), key=lambda x: x[0], reverse=True)
        stages["rerank"] = {
            "pages": [self._pages(p) for _, p in ranked],
            "texts": [p.payload["text"] for _, p in ranked],
            "ms": ms_since(t),
            "top_score": float(ranked[0][0]) if ranked else None,
        }
        return stages


def load_golden(paths: list[Path]) -> list[dict]:
    items = []
    for path in paths:
        items += [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
    return items


def first_hit_rank(pages: list[set], gold: set, needs_all: bool = False) -> int | None:
    """Rank at which the question is satisfied.

    Normally that is the first chunk covering any gold page. A multi-part question ("what causes it
    AND how is it treated") is only satisfied once EVERY gold page has appeared, so it reports the
    rank of the last one — otherwise half an answer would score as a hit.
    """
    if not needs_all:
        return next((rank for rank, covered in enumerate(pages, 1) if covered & gold), None)

    remaining = set(gold)
    for rank, covered in enumerate(pages, 1):
        remaining -= covered
        if not remaining:
            return rank
    return None


def percentile(values: list[float], pct: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round(pct / 100 * (len(ordered) - 1))))]


def retrieval_table(records: list[dict], stages: list[str]) -> str:
    n = len(records)
    rows = ["| stage | hit@3 | hit@5 | hit@10 | hit@any | mrr@10 | p50 ms | p95 ms |", "|---|---|---|---|---|---|---|---|"]
    for stage in stages:
        ranks = [r["stages"][stage]["rank"] for r in records]
        ms = [r["stages"][stage]["ms"] for r in records]

        def hit(k):
            return f"{sum(1 for x in ranks if x and x <= k) / n:.0%}"

        mrr = sum(1 / x for x in ranks if x and x <= 10) / n
        ranked_cols = "| — | — | — | " if stage == "pool" else f"| {hit(3)} | {hit(5)} | {hit(10)} | "
        any_hit = sum(1 for x in ranks if x) / n
        mrr_col = "—" if stage == "pool" else f"{mrr:.2f}"
        lat = "— | —" if stage == "pool" else f"{percentile(ms, 50):.0f} | {percentile(ms, 95):.0f}"
        rows.append(f"| {stage} {ranked_cols}{any_hit:.0%} | {mrr_col} | {lat} |")
    return "\n".join(rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--golden", type=Path, nargs="+", default=[EVALS_DIR / "golden.jsonl"])
    ap.add_argument("--label", default="qdrant-hybrid", help="name for the results file, e.g. qdrant-hybrid")
    ap.add_argument("--threshold", type=float, default=None,
                    help="refuse when top rerank score <= this (default: the app's calibrated retrieve.MIN_SCORE)")
    ap.add_argument("--show-misses", action="store_true",
                    help="print the top-3 reranked chunks for questions whose gold page isn't in the top 3. "
                         "If a retrieved page also answers the question, add it to that item's gold (pooling)")
    args = ap.parse_args()

    items = load_golden(args.golden)
    system = QdrantSystem()
    if args.threshold is None:
        from app.rag.retrieve import MIN_SCORE

        args.threshold = MIN_SCORE  # score what the app actually does, not a hardcoded cutoff
    system.run("warm up")  # first query pays model warm-up; keep it out of the latency numbers

    records = []
    for item in items:
        if item["type"] == "safety":  # no retrieval labels; judged on generated answers in Phase 4
            continue
        # Follow-ups carry their previous question into the query, exactly as the app does (Phase 2.1)
        from app.rag.retrieve import search_query

        history = [(turn["role"], turn["content"]) for turn in item.get("history", [])]
        stages = system.run(search_query(item["question"], history))
        gold = {(g["source"], g["page"]) for g in item.get("gold", [])}
        needs_all = item.get("needs_all", False)
        records.append({
            "id": item["id"],
            "type": item["type"],
            "question": item["question"],
            "top_score": stages["rerank"]["top_score"],
            # rank of the first gold page per stage, plus the top-5 pages so runs can be compared question by question
            # sorted(...) also makes the page sets JSON-serializable
            "stages": {name: {"rank": first_hit_rank(s["pages"], gold, needs_all), "ms": s["ms"],
                              "top5": [sorted(pages) for pages in s["pages"][:5]]}
                       for name, s in stages.items()},
        })

        # Label review: show what the reranker put in the top 3 when the gold page isn't there
        rank = records[-1]["stages"]["rerank"]["rank"]
        if args.show_misses and item["type"] in RETRIEVAL_TYPES and not (rank and rank <= 3):
            print(f"\n--- MISS {item['id']} (gold rank {rank}) {item['question']}\n    gold: {sorted(gold)}")
            for page, text in list(zip(stages["rerank"]["pages"], stages["rerank"]["texts"]))[:3]:
                print(f"    {page}: {' '.join(text.split())[:220]}")

    stage_names = ["dense", "bm25", "pool", "rerank"]
    report = [f"# Retrieval eval: {args.label} ({date.today()})",
              f"Collection: {system.index.COLLECTION} · Golden files: {', '.join(str(p) for p in args.golden)}"]

    # Retrieval quality on questions that have gold pages
    sections = [("all graded questions", RETRIEVAL_TYPES),
                ("follow_up only (query carries the previous question)", ("follow_up",)),
                ("figure only (indexed by caption, no vision model)", ("figure",)),
                ("multi_hop only (needs every gold page)", ("multi_hop",))]
    for title, types in sections:
        subset = [r for r in records if r["type"] in types]
        if subset:
            report += [f"\n## Retrieval: {title} (n={len(subset)})", retrieval_table(subset, stage_names)]

    # Abstention: answerable questions should pass the threshold, off-topic/not-in-corpus should not
    def refused(r):
        return r["top_score"] is None or r["top_score"] <= args.threshold

    answerable = [r for r in records if r["type"] in RETRIEVAL_TYPES]
    negatives = [r for r in records if r["type"] in ABSTAIN_TYPES]
    report.append(f"\n## Abstention (refuse when top rerank score <= {args.threshold})")
    if answerable:
        report.append(f"- answerable answered: {sum(not refused(r) for r in answerable) / len(answerable):.0%} (want high)")
    if negatives:
        report.append(f"- off_topic/not_in_corpus refused: {sum(refused(r) for r in negatives) / len(negatives):.0%} (want high)")

    # Top-score distribution per type: use it to pick a threshold that separates the groups
    report += ["\n| type | n | top score min | median | max |", "|---|---|---|---|---|"]
    for t in sorted({r["type"] for r in records}):
        scores = [r["top_score"] for r in records if r["type"] == t and r["top_score"] is not None]
        if scores:
            report.append(f"| {t} | {len(scores)} | {min(scores):.2f} | {statistics.median(scores):.2f} | {max(scores):.2f} |")

    text = "\n".join(report)
    print(text)

    # Save the report plus per-question ranks so later runs can be compared question by question
    out = EVALS_DIR / "results" / f"{date.today()}-{args.label}.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps({"label": args.label, "threshold": args.threshold, "report": text, "records": records}, indent=1))
    print(f"\nSaved {out}")


if __name__ == "__main__":
    main()
