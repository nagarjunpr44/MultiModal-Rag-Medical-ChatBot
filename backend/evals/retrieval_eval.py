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
RETRIEVAL_TYPES = ("answerable", "follow_up")  # have gold pages
ABSTAIN_TYPES = ("off_topic", "not_in_corpus")  # should be refused
CANDIDATES_PER_RETRIEVER = 15  # matches RAGService: max(15, n_results * 5) with n_results=3


def ms_since(start: float) -> float:
    return round((time.perf_counter() - start) * 1000, 1)


def page_key(meta: dict) -> set:
    """The (file, page) pairs a legacy chunk covers. Legacy pages are 0-indexed."""
    return {(Path(meta["source"]).name, meta["page"] + 1)}


class BaselineSystem:
    """Chroma (OpenCLIP) + in-memory BM25 + MiniLM reranker, mirroring RAGService._retrieve_and_rerank.
    Replaced by a Qdrant-backed system in Roadmap Phase 1."""

    def __init__(self):
        from app.services.rag_service import rag_service  # heavy import: loads OpenCLIP, Chroma, BM25, CrossEncoder

        self.collection = rag_service.collection
        self.bm25 = rag_service.bm25_retriever
        self.reranker = rag_service.reranker
        # Legacy corpus.json entries are bare strings with no page, so map chunk text -> page via Chroma's rows
        rows = self.collection.get(include=["documents", "metadatas"])
        self.page_of = {doc: page_key(meta) for doc, meta in zip(rows["documents"], rows["metadatas"]) if doc}

    def run(self, question: str) -> dict:
        stages = {}

        # Dense: OpenCLIP embedding search in Chroma (image rows have no document text, so they're skipped)
        t = time.perf_counter()
        res = self.collection.query(query_texts=[question], n_results=CANDIDATES_PER_RETRIEVER, include=["documents", "metadatas"])
        dense = [(doc, page_key(meta)) for doc, meta in zip(res["documents"][0], res["metadatas"][0]) if doc]
        stages["dense"] = {"pages": [p for _, p in dense], "ms": ms_since(t)}

        # Sparse: BM25 over corpus.json
        t = time.perf_counter()
        self.bm25.k = CANDIDATES_PER_RETRIEVER
        sparse = [(d.page_content, self.page_of.get(d.page_content)) for d in self.bm25.invoke(question)]
        stages["bm25"] = {"pages": [p for _, p in sparse], "ms": ms_since(t)}

        # Candidate pool: union deduped by text, like the app. Its order is arbitrary, so only hit@any means something
        pool = list(dict(dense + sparse).items())
        stages["pool"] = {"pages": [p for _, p in pool], "ms": 0.0}

        # Rerank the pool with the cross-encoder
        t = time.perf_counter()
        scores = self.reranker.predict([[question, text] for text, _ in pool]) if pool else []
        ranked = sorted(zip(scores, pool), key=lambda x: x[0], reverse=True)
        stages["rerank"] = {
            "pages": [page for _, (_, page) in ranked],
            "texts": [text for _, (text, _) in ranked],  # kept for --show-misses label review
            "ms": ms_since(t),
            "top_score": float(ranked[0][0]) if ranked else None,
        }
        return stages


class QdrantSystem:
    """Phase 1 system: Qdrant hybrid (dense + server-side BM25, fused by RRF) + the same MiniLM reranker.

    Candidate counts match BaselineSystem so the comparison isolates the index change, not the funnel width.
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
        return self.index.client().query_points(
            self.index.ALIAS, query=query, using=using, limit=CANDIDATES_PER_RETRIEVER, with_payload=True
        ).points

    def run(self, question: str) -> dict:
        stages = {}
        for using in ("dense", "bm25"):
            t = time.perf_counter()
            points = self._single(question, using)
            stages[using] = {"pages": [self._pages(p) for p in points], "ms": ms_since(t)}

        # Fused pool: one call, both arms, RRF inside Qdrant
        t = time.perf_counter()
        pool = self.index.search(question, limit=CANDIDATES_PER_RETRIEVER * 2, candidates=CANDIDATES_PER_RETRIEVER)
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


def first_hit_rank(pages: list[set], gold: set) -> int | None:
    """1-based rank of the first chunk covering a gold page, or None."""
    return next((rank for rank, covered in enumerate(pages, 1) if covered & gold), None)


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
    ap.add_argument("--system", choices=["baseline", "qdrant"], default="qdrant",
                    help="baseline = legacy Chroma/CLIP + in-memory BM25; qdrant = Phase 1 hybrid index")
    ap.add_argument("--label", default="baseline", help="name for the results file, e.g. baseline or qdrant-hybrid")
    ap.add_argument("--threshold", type=float, default=0.0, help="refuse when top rerank score <= this (the app's citation cutoff)")
    ap.add_argument("--show-misses", action="store_true",
                    help="print the top-3 reranked chunks for questions whose gold page isn't in the top 3. "
                         "If a retrieved page also answers the question, add it to that item's gold (pooling)")
    args = ap.parse_args()

    items = load_golden(args.golden)
    system = BaselineSystem() if args.system == "baseline" else QdrantSystem()
    system.run("warm up")  # first query pays model warm-up; keep it out of the latency numbers

    records = []
    for item in items:
        if item["type"] == "safety":  # no retrieval labels; judged on generated answers in Phase 4
            continue
        # Follow-ups are retrieved with the question alone: the baseline has no query rewriting yet
        stages = system.run(item["question"])
        gold = {(g["source"], g["page"]) for g in item.get("gold", [])}
        records.append({
            "id": item["id"],
            "type": item["type"],
            "question": item["question"],
            "top_score": stages["rerank"]["top_score"],
            # rank of the first gold page per stage, plus the top-5 pages so runs can be compared question by question
            # sorted(...) also makes the page sets JSON-serializable
            "stages": {name: {"rank": first_hit_rank(s["pages"], gold), "ms": s["ms"],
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
              f"System: {args.system} · Golden files: {', '.join(str(p) for p in args.golden)}"]

    # Retrieval quality on questions that have gold pages
    for title, types in [("answerable + follow_up", RETRIEVAL_TYPES), ("follow_up only (no query rewriting yet)", ("follow_up",))]:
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
