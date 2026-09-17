"""Show what retrieval does with one question, stage by stage.

The fastest way to answer "why did it say that?": you see the candidates, their scores, and which
ones cleared the gate and reached the LLM.

Run from backend/:
  .venv/bin/python -m scripts.inspect_query "what causes a bedsore?"
  .venv/bin/python -m scripts.inspect_query "how do I prevent them?" --history "what causes a bedsore?"
"""
import argparse
import textwrap
import time

from app.rag import index, retrieve


def show(points, scores=None, limit=8):
    for rank, point in enumerate(points[:limit], 1):
        payload = point.payload if hasattr(point, "payload") else point
        pages = payload.get("page_start")
        if payload.get("page_end") and payload["page_end"] != pages:
            pages = f"{pages}-{payload['page_end']}"
        score = f"{scores[rank - 1]:+7.2f}" if scores else f"{getattr(point, 'score', 0):7.3f}"
        head = f"  {rank:>2}. {score}  {payload['source']} p.{pages}"
        section = payload.get("section_path") or ""
        print(f"{head}  {section[:60]}")
        print(textwrap.fill(" ".join(payload["text"].split())[:200], 110,
                            initial_indent=" " * 16, subsequent_indent=" " * 16))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("question")
    ap.add_argument("--history", nargs="*", default=[], help="previous user question(s), oldest first")
    args = ap.parse_args()

    history = [("user", turn) for turn in args.history]
    query = retrieve.search_query(args.question, history)
    print(f"\nQUESTION : {args.question}")
    print(f"SEARCHED : {query}" + ("  (previous question carried in)" if query != args.question else ""))

    t = time.perf_counter()
    candidates = index.search(query, limit=retrieve.CANDIDATE_POOL, candidates=retrieve.CANDIDATE_POOL // 2)
    print(f"\n1. HYBRID SEARCH — {len(candidates)} candidates in {(time.perf_counter() - t) * 1000:.0f} ms "
          f"(meaning + keywords, fused by rank)")
    show(candidates)

    t = time.perf_counter()
    scores = retrieve.reranker().predict([[query, p.payload["text"]] for p in candidates])
    ranked = sorted(zip(scores, candidates), key=lambda pair: pair[0], reverse=True)
    print(f"\n2. RERANK — reordered in {(time.perf_counter() - t) * 1000:.0f} ms")
    show([p for _, p in ranked], [float(s) for s, _ in ranked])

    chunks, kept = retrieve.select([p.payload for _, p in ranked], [s for s, _ in ranked])
    print(f"\n3. GATE (keep score > {retrieve.MIN_SCORE}) and SELECT (max {retrieve.TOP_K}, "
          f"max {retrieve.MAX_PER_PAGE} per page)")
    if not chunks:
        print("   nothing cleared the gate → the app refuses without calling the LLM")
    else:
        show(chunks, kept)
        print(f"\n   → {len(chunks)} sources sent to the LLM as [1]..[{len(chunks)}]")


if __name__ == "__main__":
    main()
