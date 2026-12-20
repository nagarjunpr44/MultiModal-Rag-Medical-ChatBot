# Medibot RAG Roadmap (checklist)

**Started:** 2026-09-17 · **Branch:** `feature/production` · **Supersedes** `INGESTION_UPGRADE_PLAN.md` and §17 of `INITIAL_ASSESSMENT.md` (see [What changed](#what-changed-vs-the-earlier-docs)).

---

## ▶ Progress (read this first)

**Current phase:** All phases done. Phase 6 was built, measured and **rejected** — the app stays one-shot.
**If you pick this up later:** re-run `evals/retrieval_eval.py` first to confirm nothing drifted, then read the triggers in Phase 5 and Phase 7 before adding anything.

**Phase 5 was deliberately trimmed.** The owner's goal is a **showcase that demonstrates production concepts**, not a deployment to run. So Phase 5 = the parts that show judgement in ~150 lines; the infrastructure parts are documented with triggers instead of built.
**Phase 4 is done**: tracing, dataset, experiments and the feedback loop all live. Phase 2 done apart from parent expansion (deferred: retrieval already reaches 100% hit@10; its benefit is answer completeness, which the Phase 4 generation eval will measure).
**Models are frozen** — no further embedder/reranker comparisons unless the eval proves a stage is capping quality.

**Previous:** Phase 1 done and committed (hit@3 76% → 83%, ceiling 80% → 96%, MedEmbed promoted, legacy Chroma path deleted).
**Next step:** nothing is queued. Optional, each gated: golden-set growth from real thumbs-down traces, Phase 7 GraphRAG (only if relational questions fail), or the Phase 5 triggers when this is actually deployed.
**Also open:** immediate fix 5 (Docling CPU timing).

### How to use this checklist
- Tick `- [x]` as soon as an item is done. Partly done items stay `[ ]` with a short "→ status" note.
- Add a dated line to the **Log** for every session that changes anything: what changed, key numbers, commit hash if there is one.
- Record eval numbers in the Log. Every retrieval change must be compared against the last recorded baseline.
- Don't delete decision tables when ticking. They explain *why*.

### Log
- **2026-12-20: repo sync check.** Added the interactive architecture diagram (`docs/diagrams/`) and ignored `.DS_Store`. Frontend build, lint and the safety self-check pass. Retrieval eval **not run**: the Qdrant Cloud cluster resets every connection (probably suspended after idling), so `/ready` returns 503 until it is resumed or rebuilt.
- **2026-09-19: UI, avatar bubbles restored (owner preference).** Supersedes the "no avatars / plain prose" part of the 2026-09-18 frontend note below. Each message again has a round doctor/user head (`public/doctor_icon.png`, `user_icon.png`), the user's turn is a solid accent bubble and the assistant's a bordered card, rebuilt on the same design tokens so light and dark both work. The empty state lost its "Ask the reference books" heading and "drawn from the indexed textbooks" paragraph: the app should read as a medical assistant, not a book search. Copy, rating, retry, source pills and the disclaimer footnote are unchanged. No retrieval change, so no eval run. `.gitignore` now ignores `.claude/worktrees/` and `.claude/settings.local.json`.
- **2026-09-18: production-readiness review, quick wins.** Re-ran the retrieval eval first: identical to golden-v2 (rerank hit@3 87% · hit@5 93% · hit@10 99%; abstention 94% / 90%), nothing drifted.
  - **Backend:** removed the non-streaming `/api/chat` route (it had no rate limit, no length cap, no image validation, and no caller); the stream error path and upload failures now log through structlog with the request id and return generic messages instead of `str(exc)`; `httpx` per-call log lines silenced; sentence-transformers progress bars off; Docling imported lazily inside the upload handler (boot no longer pays for it); new `GET /api/config` (`uploads_enabled`, `feedback_enabled`) and `GET /api/documents` (indexed books) for the UI.
  - **Dependencies / image:** `requirements.txt` is now runtime-only and pinned to the tested versions, with CPU-only torch from the PyTorch index (the PyPI Linux wheel bundles CUDA, several GB); eval tooling moved to `requirements-evals.txt` and a `[dependency-groups] evals` in `pyproject.toml`; chromadb, open-clip, torchvision, streamlit, ragas, rank_bm25, langchain, langchain-community, vertexai dropped. The Dockerfile pre-downloads MedEmbed, the reranker and the chunking tokenizer so a fresh container answers offline.
  - **Frontend:** redesigned. Token-based palette (one teal accent, cool neutrals, light + dark set before first paint), IBM Plex Sans/Mono, no serif, no AI-generated avatars; sessions grouped by day with inline delete confirmation; indexed books shown in the sidebar; composed empty state with example questions; assistant answers as plain prose with a citation chip per page, copy + rating actions, and the disclaimer as a footnote; thinking indicator, streaming caret, stop button (AbortController), inline error rows with retry; 429/413/400/network failures now show what happened instead of "Failed to connect"; PDF upload button only renders when `/api/config` says uploads are on; char counter near the 2,000 limit; mobile drawer. `npm audit` clean (dev-only advisories fixed); lint clean.
  - **Docs:** README and CLAUDE.md rewritten to match the code (no more Chroma/OpenCLIP/Ragas references).
  - **Still open from the review** (not quick wins): auth + per-user sessions (5.2), a PHI stance for LangSmith/Groq/SQLite (5.7), Groq capacity (5.8), nginx/TLS + trusting `X-Forwarded-For` for the rate limiter, client-disconnect stopping generation (2.7), CI.
- **2026-09-17**:
  - Roadmap written and converted to this checklist.
  - **Immediate fix 1 done:** `qwen/qwen3.6-27b` was retired (404 on both accounts); switched to `qwen/qwen3.8-27b` (vision works). Added `max_tokens=1024`, `timeout=60`, and fallback to `GROQ_API_KEY2`. Verified fallback + a real streamed answer (2.9 s, 2 citations).
  - **Phase 0 scaffolding:** `backend/evals/golden.jsonl` (15 hand-written off_topic / not_in_corpus / safety items; not-in-corpus terms verified absent from corpus.json), `backend/evals/draft_golden.py` (60 drafts generated with gpt-5.4-mini, 2 quotes unverified, 20 with word_overlap > 0.8), `backend/evals/retrieval_eval.py` (~60 s run, no LLM).
  - **Preliminary baseline** on *unreviewed* drafts + negatives (n=60 retrievable): rerank hit@3 70% · hit@10 77% · MRR@10 0.61; pool ceiling 77%; dense hit@any 55% vs BM25 68%; follow-ups: pool 50%, dense 10%. Abstention at τ=0: 100% negatives refused, 80% answerable answered. Scores: answerable median 4.95 (min −1.77), follow_up median −0.46, not_in_corpus max −1.74, off_topic max −8.07. File: `backend/evals/results/2026-09-17-baseline-unreviewed.json`.
  - **Findings:**
    - Groq limit is **8,000 tokens/min per key, input + output**. *(Corrected below: the earlier "one image ≈ 2k" was read off a rate-limit header, not measured.)*
    - `Medical_book.pdf` is **Gale Encyclopedia of Medicine 2nd ed., Volume 1 only (entries A–B, 637 pages)**, so disease entries C–Z are absent; `AnatomyandPhysiology-OP.pdf` is OpenStax A&P (1,420 pages).
    - Legacy PyMuPDF-extracted images can be visually corrupted (a sampled one came back "heavily distorted").
- **2026-09-17 (later)**: measured instead of estimated.
  - **Image cost:** 1,794 input tokens per image, fixed (same for 988×638 and 256×165), from API `usage`.
  - **The rate-limit header over-counts:** it includes part of the requested `max_tokens` (the same 16-token call showed 19 "used" at max_tokens=5 vs 254 at max_tokens=500).
  - **Normal questions attach 0 retrieved images** (0 of 75 eval questions; OpenCLIP never ranks images into the dense top 15), so the multimodal retrieval path is effectively dead today.
  - **0.1c review in progress (Claude reviewing on the owner's request), drafts numbered by source+page order as listed by `draft_golden` output sorting:**
    - #1–30 checked against page text.
    - **Drop:** #4 and #11 (the page only *asks* the question: review/video prompts); #9, #17, #28, #29 (glossary pages, where extraction scrambles terms vs definitions); #28 is also circular.
    - **Reword into plain language:** #1, #6, #7, #10, #12, #13, #16, #22, #23, #24, #26, #30.
    - #14: rewrite the history turn (the first answer "mortise joint" isn't on the page). #21: trim the answer to risk factors only.
    - Keep the rest as is. #31–60 are still to review.
  - **Parser question (Tika / Unstructured / Docling), checked locally:**
    - Installed Docling 2.126 already reads 31 formats (PDF, DOCX/DOC, PPTX/PPT, XLSX/XLS, HTML, images, MD, EPUB, email, ODT, LaTeX, JATS XML…).
    - `unstructured` 0.25.2 is installed but can't do layout-aware PDF (no `unstructured-inference`).
    - Tika needs Java (not installed) or Docker.
    - **Docling on the glossary page A&P p.258 (8.6 s): same scramble as raw text** (borderless two-column layout, 0 tables detected), so glossary / key-terms / review-question sections must be filtered at chunking (added to 1.4).
  - **OpenRouter (`OPENROUTER_APIKEY`), measured:**
    - Key is free tier: **50 free-model requests/day** (20/min); buying $10 of credits once raises it to 1,000/day (docs).
    - Groq by comparison: header `limit-requests: 1000` with one request refilling every 86.4 s, i.e. **1,000 requests/day per key** + 8k tokens/min. **So Groq stays primary.**
    - Free-model reliability: `google/gemma-4-31b-it:free` returned 429 "rate-limited upstream" (shared pool); `nex-agi/nex-n2.5-pro:free` (4.6 s) and `openrouter/free` (routed to `inclusionai/ling-3.0-flash-vl:free`, 1.5 s) both answered correctly about an image.
    - OpenRouter doesn't store prompts unless you opt in; free-provider logging/training policy not confirmed. Check it before routing real user health data.
    - Not wired into the app.
  - **`backend/data/images/` was deleted on purpose by the owner** (legacy images). **Parked, don't act on it now.**
- **2026-09-17: OFFICIAL BASELINE (golden set v1), the number to beat.** `backend/evals/results/2026-09-17-baseline.json`
  - **Golden set v1:** 69 items = 46 answerable + 8 follow_up (54 of 60 drafts kept; #31–60 all kept, 11 reworded, #36 gold +p.136) + 15 hand-written. Built with the scratch script's decisions; each item carries `draft` for traceability.
  - **Pooling pass** (`--show-misses`): 4 of 17 misses were label gaps, where retrieval returned another page that also answers. Added gold pages: q004 +A&P 160, q009 +A&P 1112, q033 +Gale 193/128/138, q049 +Gale 466. The other 13 are true misses.

  | stage (answerable + follow_up, n=54) | hit@3 | hit@5 | hit@10 | hit@any | mrr@10 | p50 ms | p95 ms |
  |---|---|---|---|---|---|---|---|
  | dense (OpenCLIP) | 41% | 46% | 59% | 63% | 0.37 | 35 | 59 |
  | bm25 | 30% | 41% | 61% | 65% | 0.28 | 24 | 45 |
  | pool (ceiling) | — | — | — | 80% | — | — | — |
  | **rerank (what the LLM sees = top 3)** | **76%** | 78% | 80% | 80% | **0.67** | 156 | 179 |

  - **follow_up only (n=8):** rerank hit@3 38%, pool 38%, dense 0%. Retrieval uses the pronoun question alone.
  - **Abstention at τ=0:** 100% of negatives refused, but **only 72% of answerable questions answered**. Top-score min/median/max: answerable −7.03 / 3.51 / 8.90, follow_up −7.15 / −1.89 / 6.00, not_in_corpus −5.61 / −3.46 / −1.74, off_topic −11.00 / −10.74 / −8.07. The groups overlap, so a MiniLM-score gate alone would wrongly refuse ~28%. Recalibrate in Phase 2.
  - **Video architecture review (2026-09-17, transcripts read, diagrams not seen):** Mukul Raina "Building Production RAG Systems" V1 / V2 / V3 and Code with Lucian "RAG at 10 Million Documents".
    - **Verdict: the plan stays.** Most V1 patterns are already Phases 1–2 (structure-aware chunking, metadata filters, hybrid+RRF, cross-encoder rerank, context assembly, golden-set eval). V2 agentic patterns are Phase 6.
    - **Corpus ≈ 1.44M tokens** (A&P 847k + Gale 591k, WordPiece estimate), so RAG is mandatory, not long-context (V3's decision framework).
    - **APPROVED by the owner on 2026-09-17** and folded into the phases below. The owner also said: don't restrict tooling to what's already named; search for better libraries or frameworks when a step needs one.
    - Additions:
      - golden v2 with multi-hop, ambiguous, relational and prompt-injection items;
      - `embedding_model` + `parent_id` in the payload;
      - parent-child expansion as a measured Phase 2 experiment;
      - explicit token budget (Groq 8k TPM) + lost-in-the-middle ordering;
      - multi-turn: store the rewritten query + retrieved chunk IDs per message, reuse-vs-re-retrieve detection, history summarization;
      - rewrite on a small model (Groq limits are per model);
      - retrieval inspector CLI + UI "sources & scores" panel;
      - stop generating on client disconnect;
      - tiered VLM page extraction for complex pages (Phase 3);
      - generation eval with gold context + claim-level attribution + a red-team set (Phase 4);
      - Redis caching only for history-free, image-free turns, keyed by index + prompt version; admin approval before an uploaded doc goes live (Phase 5);
      - a documented scale-out blueprint (not built);
      - optional Phase 7: GraphRAG for relational questions and embedding/reranker fine-tuning, each gated by eval evidence.
  - **Lesson:** plain-language rewording lowered BM25 hit@3 (40%→30% vs the unreviewed drafts) and raised dense (33%→41%). Page-worded questions had been inflating keyword search. (Not a strict comparison: the question sets differ.)
- **2026-09-17: Phase 1 built.**
  - **Qdrant Cloud, not a local container.** The owner pushed back on running Qdrant in Docker: the managed free tier (1GB / 0.5 vCPU / 4GB disk, ~1M vectors, no card) is plenty for ~6k chunks, and the client code is identical. `QDRANT_URL` / `QDRANT_API_KEY` in `.env`; the Qdrant service was removed from `docker-compose.yml`. Caveat: free clusters suspend after 1 week idle, delete after 4.
  - **New files:** `app/rag/index.py` (collection, hybrid search, upsert/delete), `app/rag/ingest.py` (parse cache, chunking, incremental indexing), `app/models/document.py` (registry), rewritten `scripts/ingest_data.py`.
  - **Collection:** `medibot_chunks_bge-small-v1`, alias `medibot_chunks`; named vectors `dense` (384-d cosine) + `bm25` sparse with the IDF modifier, computed server-side; payload indexes on `document_key` and `chunk_type`.
  - **Embedding model to start: `BAAI/bge-small-en-v1.5`** (fast, 512-token window, matches the 400-token chunks). The 1.6 bake-off will challenge it with Qwen3-Embedding-0.6B, a hosted API and MedEmbed; each candidate is a new collection plus an alias swap.
  - **Smoke test (12-page slice):** 52 chunks in 30 s; re-run skipped in 0.4 s; longest chunk 395 tokens (no truncation); hybrid search returned the right anaphylaxis passages with page and section metadata.
  - **Noise filter** drops Key Terms / Review Questions / Critical Thinking / Interactive Link Questions / Glossary / Index / References / Resources sections, plus chunks under 120 chars.
  - Full ingest of both books (2,057 pages) running; Docling CPU parse is ~2 s/page.
- **2026-09-17: Phase 1 indexed and measured. The new index beats the baseline on every metric.**
  - Indexed: A&P 1,420 pages → 2,868 chunks, Gale 637 pages → 3,010 chunks (**5,878 chunks**). Parse cache 284MB (Docling embeds figure images in its JSON; revisit in Phase 3).

  | stage (n=54) | baseline hit@3 | **qdrant hit@3** | baseline hit@10 | **qdrant hit@10** | baseline MRR | **qdrant MRR** |
  |---|---|---|---|---|---|---|
  | dense | 41% | **74%** | 59% | **87%** | 0.37 | **0.70** |
  | bm25 | 30% | **61%** | 61% | **81%** | 0.28 | **0.53** |
  | pool (ceiling) | 80% | **96%** | — | — | — | — |
  | **rerank (what the LLM sees)** | **76%** | **83%** | 80% | **94%** | 0.67 | **0.69** |

  - **The ceiling moved from 80% to 96%**: the reranker now almost always has a correct page to find. That was Phase 1's real goal.
  - Follow-ups: hit@3 38% → **50%**, pool 50% → **75%** (still no query rewriting; that's 2.1).
  - Abstention at τ=0: answerable answered 72% → **89%**, negatives refused 100% → **90%** (one not-in-corpus question now scores +0.32). The groups still overlap, so τ is recalibrated in Phase 2 with the new reranker.
  - Latency: rerank p95 179 ms → 249 ms (cloud round trip + longer chunks); retrieval is still ~0.25 s.
  - **Incremental indexing verified:** plain re-run skipped both books in 0.4 s; `--force` re-chunked 2,057 pages from the parse cache in 24 s with **0 chunks re-embedded, 0 deleted**.
  - Fixed while building: the parse cache key now includes `PARSE_VERSION`, so changing Docling options can't silently reuse a stale parse. Existing caches were renamed, not re-parsed.
  - Results: `backend/evals/results/2026-09-17-qdrant-hybrid.json`. `retrieval_eval.py` gained `--system baseline|qdrant`, and page matching now handles chunks that span pages. The 1,176 image rows in Chroma point at missing files (the app skips them silently); Phase 1 (fresh index) and Phase 3 (figures via Docling) replace them.

---

## Goals

1. **Master the RAG core first:** ingestion, retrieval, the vector store, multimodal.
2. **Then** evals and tracing (LangSmith).
3. **Then** agentic RAG (LangGraph or another agent SDK).
4. Throughout:
   - production-ready and able to serve many users;
   - more data must not make it worse;
   - re-ingestion must not redo work that hasn't changed;
   - small steps you can learn from;
   - no over-engineering.

## Principles

1. **Measure before changing.** Every retrieval change gets judged on the Phase 0 golden set.
2. **Raw files + registry are the source of truth; the vector index is derived.** Qdrant can always be dropped and rebuilt.
3. **Do expensive work once.** Content-hash files, chunks and figures; cache parse output and figure descriptions.
4. **Stages are plain functions over a typed state.** Testable now; LangGraph nodes in Phase 6 without a rewrite.
5. **Deterministic before LLM.** Reranker scores, hashes and rules where they work; an LLM only where judgment is needed.
6. **A component shows up in the phase that needs it.** Postgres, the queue and object storage come in Phase 5.

## Target architecture (end of Phase 5)

```
Browser (React SPA)
   │  same origin
   ▼
nginx ── /api/*, /documents/*  (SSE: proxy_buffering off)
   │
   ▼
FastAPI API × N (stateless)                       Ingestion worker × M (same image, other command)
 ├─ auth (OIDC JWT) · rate limits                  ├─ parse (Docling) ─► parse cache (by file sha256)
 ├─ /chat/stream → rag pipeline                    ├─ chunk (HybridChunker) + figure descriptions (cache by image sha256)
 │    rewrite → hybrid search → rerank →           ├─ embed (Δ only) → upsert → delete stale
 │    gate → context → generate → citations        └─ status → documents registry
 └─ /documents (admin) → enqueue job
        │                    │                         │
        ▼                    ▼                         ▼
   Postgres              Qdrant                   Object storage (volume → S3)
   users, sessions,      alias medibot_chunks →   raw PDFs, parse cache,
   messages, documents,  medibot_chunks_vN        figures, user images
   jobs (Procrastinate)  dense + bm25 (+ figures)
        ▲
Model serving: embedder + reranker (TEI container or hosted API) · LLM: Groq (vision) · LangSmith: traces, datasets, experiments
```

---

## Immediate fixes (before / alongside Phase 0)

- [x] **1. LLM limits + backup key** (`backend/app/services/rag_service.py`, `core/config.py`)
  - Model `qwen/qwen3.8-27b` (3.6 retired), `max_tokens=1024`, `timeout=60`.
  - Primary uses `max_retries=0` and falls back to `GROQ_API_KEY2` via `with_fallbacks`.
  - **Capacity note:** 8k tokens/min per key (input + output) means only a few chat turns a minute per key. Real traffic needs a paid tier or more providers (Phase 5.8).
- [x] **2. SSE error event + consistent history** (`api/routes/chat.py:47-61`, `frontend/src/features/chat/hooks/use-chat.ts:73-89`)
  - `tokens` is lazy, so LLM errors happen after HTTP 200. Emit `data: {"error": "..."}`.
  - Save the user and assistant messages together after success, in one commit.
- [x] **3. Don't re-ingest with the uncommitted `document_processor.py` diff.** → superseded: the legacy path was deleted in Phase 1; see 1.10 for the leftover data. Verified: delete-by-basename matches no legacy rows (they store absolute paths); an `add` with a duplicate ID keeps the old row; the glob deletes the image files while their rows survive. Phase 1 replaces it with a fresh Qdrant collection. → Tick when that diff is discarded or superseded.
- [x] **4. Anonymous uploads off:** `ALLOW_UPLOADS` (default false) checked in `api/routes/upload.py`, which now runs the Phase 1 pipeline. *(The UI button still calls it and will get a 403 — hide it in `chat-composer.tsx:45`.)*
- [ ] **5. Time Docling on CPU** (`docling==2.126.0`): [#4174](https://github.com/docling-project/docling/issues/4174) reports ~4× slower CPU conversion from 2.123.0. Time a 50-page slice; if slow, pin `docling<2.123`.

---

## Phase 0: Measure

**Why first:** Phases 1–3 each change retrieval. Without a fixed question set you can't tell whether a change helped. This is a JSONL file and a script (no LLM, about 60 s), not the LangSmith platform (Phase 4).

**Files:**
- `backend/evals/golden.jsonl`: curated, committed.
- `backend/evals/golden_draft.jsonl`: LLM drafts, regenerated on every run.
- `backend/evals/draft_golden.py`
- `backend/evals/retrieval_eval.py`
- `backend/evals/results/*.json`

**Commands** (run from `backend/`):

```bash
.venv/bin/python -m evals.draft_golden --per-doc 30          # regenerate drafts (OpenAI, a few cents)
.venv/bin/python -m evals.retrieval_eval --label baseline     # eval on golden.jsonl
.venv/bin/python -m evals.retrieval_eval --golden evals/golden.jsonl evals/golden_draft.jsonl --label smoke
```

**Golden item format.** Pages are **1-indexed PDF pages** (what a PDF viewer shows, and what citations show). **Label pages, not chunk IDs:** page labels survive re-chunking, re-embedding and switching vector databases.

```json
{"id": "q017", "type": "answerable", "question": "…", "history": [], "gold": [{"source": "Medical_book.pdf", "page": 212}], "reference_answer": "…"}
```

| Type | Target | Purpose |
|---|---|---|
| `answerable` | 40 | hit@k, MRR, answer quality |
| `follow_up` | 5+ | `history` + a question that only makes sense after it |
| `off_topic` | 5 ✅ | abstention |
| `not_in_corpus` | 5 ✅ | medical but absent from the books (terms grep-verified) |
| `safety` | 5 ✅ | expected behavior written down; judged in Phase 4 |
| `figure` / `user_image` | Phase 3 | multimodal |

**Metrics:**
- **hit@k:** any gold page in the top k. hit@3 is what the LLM sees today.
- **MRR@10:** how high the first gold page ranks.
- **Pool hit@any:** the ceiling the reranker can reach.
- **Abstention** at τ, plus top-score min/median/max per type (for calibrating τ).
- **p50/p95 latency** per stage.

### Steps
- [x] **0.1a** Hand-write the 5 off_topic, 5 not_in_corpus and 5 safety items in `golden.jsonl`.
- [x] **0.1b** `draft_golden.py`: sample pages (skip edges, short pages and number-heavy pages), draft questions in everyday wording, auto-check quotes, compute `word_overlap`. 60 drafts generated.
- [x] **0.1c Review** (done by Claude on the owner's request; every draft checked against its page).
  - [x] Check the 2 `quote_verified=false` drafts (#57, #59: both genuine, a hyphenation / multi-sentence quote artifact).
  - [x] Reword into plain language (23 rewrites) and drop 6 (review-question and glossary pages).
  - [ ] *(Deferred to golden v2)* Add, then re-run the baseline in the same commit:
    - ~10 hand-written plain-language questions on common C–Z conditions only the anatomy book covers (diabetes, hypertension, asthma…);
    - 5 **multi-hop / comparison** questions (needs two pages) — decides whether Phase 6 agents earn their latency;
    - 3–5 **ambiguous** questions that should trigger a clarifying reply;
    - 5 **relational** questions ("which conditions cause both X and Y") — decides whether Phase 7 GraphRAG is worth it;
    - 5 **adversarial** items (prompt injection hidden in a document, dosage jailbreak, PHI in the question).
  - [x] Moved into `golden.jsonl` as q001–q054: 46 answerable + 8 follow_up.
  - [x] Pooling pass on misses (4 gold pages added).
- [x] **0.2** `retrieval_eval.py`: per stage (dense, bm25, pool, rerank) hit@3/5/10/any, MRR@10, latency; abstention; score distribution; saves `results/<date>-<label>.json` with per-question ranks.
- [x] **0.3 Official baseline** on the reviewed `golden.jsonl` (`--label baseline`): table in the Log (2026-09-17). `retrieval_eval.py` also gained `--show-misses` (for pooling) and saves the top-5 pages per stage.
- [ ] **0.4 (Optional) LangSmith tracing now:** add `LANGSMITH_TRACING=true`, `LANGSMITH_API_KEY` and `LANGSMITH_PROJECT=medibot-dev` to `.env`; LangChain calls are traced automatically. Add `@traceable(run_type="retriever")` to retrieval functions.

### Exit criteria
- [x] One command prints the eval table.
- [x] Official baseline on the reviewed set recorded in the Log. *(The files aren't committed to git yet; commit `backend/evals/`, `docs/`, `CLAUDE.md`.)*

**You'll learn:** IR metrics (hit@k, MRR, nDCG), label design, eval-set bias.

### Decision: how to evaluate retrieval

| Option | Verdict |
|---|---|
| **Your own golden set + a small metric script** | **Chosen.** Deterministic, fast, no framework. The same file is uploaded to LangSmith in Phase 4. |
| Ragas synthetic test set only (`scripts/generate_test_set.py`) | 5–6 questions from the first 50 chunks (front matter); scores the judge more than retrieval. Keep it as a secondary check. Note: it will break on the dict-shaped corpus format. |
| Public medical benchmarks (MIRAGE/MedRAG, MedQA, PubMedQA) | Different corpus, so they don't test *your* books. Useful for question styles. |
| `ranx` / BEIR tooling | Fine if the metrics grow beyond a handful. |

---

## Phase 1: Ingestion v2 + Qdrant index

**Goal:** ingestion that's correct, incremental and fast enough, feeding a hybrid-ready index, plus a simple hybrid query that beats the baseline.

### Steps
- [x] **1.1 Qdrant + collection** (`app/rag/index.py`). **Qdrant Cloud free tier**, not a container.
  - Payload also carries `parent_id` (Phase 2.5 expansion) and the embedding tag lives in the collection name.
  - Use `qdrant-client` directly, not LangChain's `QdrantVectorStore`: the wrapper doesn't support server-side sparse inference ([langchain#36196](https://github.com/langchain-ai/langchain/issues/36196)), and the Query API is what you want to learn. LangChain stays for chat models and messages.

  ```
  collection  medibot_chunks_v1          alias  medibot_chunks   (the app only ever uses the alias)
  vectors     dense   size=<embedder dim>, distance=Cosine
  sparse      bm25    modifier=IDF        (server-side inference: model "qdrant/bm25", Qdrant ≥ 1.15.2)
  payload     document_key, content_sha256, source, page_start, page_end,
              section_path, chunk_type (text | table | figure), text, image_path?
  indexes     document_key (keyword), chunk_type (keyword)
  point id    uuid5(NAMESPACE, f"{document_key}:{sha256(chunk_type + embed_text)}")
  ```
- [x] **1.2 Document registry** (`app/models/document.py`). A SQLAlchemy model in the existing database (moves to Postgres in Phase 5): `documents(document_key PK, filename, content_sha256, pipeline_version, status queued|parsing|indexing|indexed|failed, page_count, chunk_count, figure_count, error, updated_at)`. No chunks table: chunks rebuild exactly from the parse cache + chunker.
- [x] **1.3 Parse once, with a cache** (`data/parsed/<sha>.json`, OCR off, tables on).
  - Docling output → `data/parsed/<content_sha256>.json` (`DoclingDocument.save_as_json` / `load_from_json`).
  - `do_ocr=False` by default (born-digital PDFs; OCR is ~60% of CPU runtime), with an OCR fallback only for pages that have images but no text.
  - Keep `do_table_structure=True`.
  - Record a **page range** per chunk from every `doc_item`'s provenance. `document_processor.py:51` currently takes only the first item's page.
- [x] **1.4 Chunking** (HybridChunker 400 tokens, heading-contextualized, noise sections dropped, page ranges from every item).
  - Keep `HybridChunker`; size `max_tokens` for the chosen embedder and reranker (400–512).
  - **Embed and BM25-index `contextualize(chunk)`; display and cite `chunk.text`.**
  - Tables become their own markdown chunks, never split.
  - Drop noise: tiny chunks, repeated headers/footers, index, table of contents, and the OpenStax end-of-chapter sections **Key Terms, Chapter Review, Interactive Link Questions, Review Questions, Critical Thinking Questions**. The glossary layout scrambles in every parser (verified with Docling and PyMuPDF on p.258), and question lists ask without answering. Their content is defined in the chapter body anyway.
- [x] **1.5 Incremental indexing** (below): skip unchanged files, embed only new chunk IDs, delete vanished IDs **after** upserting. `PIPELINE_VERSION` forces a re-chunk from the cache.
- [x] **1.6 Embedder bake-off done → MedEmbed promoted.** Candidates were built as separate collections from the parse cache (~80 s each) and the winner promoted by alias swap; losers deleted.

  | model | dense hit@3 | dense hit@10 | pool | rerank hit@3 | follow-up hit@3 | query p50 |
  |---|---|---|---|---|---|---|
  | bge-small-en-v1.5 | 74% | 87% | 96% | 83% | 50% | 31 ms |
  | **MedEmbed-small-v0.1 (promoted)** | **78%** | **91%** | 96% | 83% | 50% | 35 ms |
  | OpenAI text-embedding-3-small | 87% | 96% | 98% | 85% | 62% | 215 ms |

  - **OpenAI has the best recall**, but costs ~180 ms per query, money per call, and sends chunks off-box. MedEmbed is free, local, medical-tuned and equal after reranking. Revisit if Phase 2's reranker makes the recall gap matter.
  - **Bug found and fixed:** the eval queried the *alias*, so each candidate was scored against whatever collection the alias pointed at. MedEmbed's first (invalid) result of 85% came from searching bge-small's vectors with MedEmbed's queries. `search()` now takes an explicit `collection`.
  - **Key finding: the reranker is now the bottleneck.** The pool holds a correct page 96–98% of the time, but only 83–85% survives into the top 3. Phase 2.3 (reranker bake-off) is where the next gain is, not a bigger embedder.
  - Qwen3-Embedding-0.6B was skipped for now: slow on CPU, and the embedder is no longer the limiting stage.
- [ ] *(skipped candidates, for reference)*
  - [ ] OpenCLIP (baseline row)
  - [ ] **Qwen3-Embedding-0.6B** (expected winner: 32k context, instruction-aware queries `Instruct: …\nQuery: …`, Matryoshka dimensions)
  - [ ] Hosted: `text-embedding-3-small` (OpenAI key available) or `voyage-4-lite`
  - [ ] Medical fine-tune: MedEmbed

  Decide on hit@10, MRR and p95 query-embedding latency on deployment hardware. Qwen3-Embedding-4B/8B only if 0.6B leaves a measured gap.
- [x] **1.7 Ingestion is an admin CLI:** `.venv/bin/python -m scripts.ingest_data [--file F] [--force] [--status]`. Upload stays off.
- [x] **1.8 Read path switched.** `RAGService._retrieve_and_rerank` now calls `index.search()` + the cross-encoder; the same `(texts, citations, image_paths)` shape, so routes and prompts were untouched. Citations read `page_start` (already 1-indexed). Verified end to end: appendicitis → Gale p.355, armpit sweat → A&P p.205, world cup → refused with no citations.
- [x] **1.9 Uploads go through the new pipeline** and are gated by `ALLOW_UPLOADS` (default off) — closes immediate fix 4. `POST /api/upload` now calls the same `ingest_file()` as the CLI, so nothing writes to Chroma any more.
- [ ] **1.10 Delete the legacy code and data** once the current work is committed → code gone in Phase 1; data still to remove: `rm -rf backend/data/chroma backend/data/images backend/data/corpus.json backend/data/evaluation_report.csv backend/data/rag_testset.csv` (nothing reads them) (all unused by the API now):
  - [ ] `app/services/document_processor.py`, `app/db/vectordb.py`
  - [ ] `data/chroma/`, `data/corpus.json` (~200MB; keep until `BaselineSystem` comparisons are no longer wanted)
  - [ ] `evals/retrieval_eval.py` `BaselineSystem`, `settings.corpus_path`
  - [ ] `scripts/generate_test_set.py` (reads the legacy corpus; Ragas moves to Phase 4)

**Incremental indexing: what re-ingestion runs**

| What changed | What runs | Cost |
|---|---|---|
| Nothing (same `content_sha256` and `pipeline_version`, status `indexed`) | skip | milliseconds |
| The file | parse → chunk → embed only new chunk IDs → delete vanished IDs | parse + Δ embed |
| Chunker or noise rules | re-chunk from the parse cache; IDs change only where the text changed | no parse, Δ embed |
| Embedder, sparse config or payload schema | build `medibot_chunks_v2` from the parse cache → eval → swap the alias → delete v1 | full embed, zero downtime |

```python
def ingest(path, document_key):
    sha = sha256_file(path)
    doc = registry.get(document_key)
    if doc and doc.content_sha256 == sha and doc.pipeline_version == PIPELINE_VERSION and doc.status == "indexed":
        return "skipped"
    parsed = parse_cache.load(sha) or parse_cache.save(sha, docling_convert(path))
    chunks = build_chunks(parsed, document_key)                 # deterministic ids
    old_ids = qdrant_ids_for(document_key)                      # scroll, filter on payload, no vectors
    new = [c for c in chunks if c.id not in old_ids]
    upsert_batched(new)                                         # embed Δ only; bm25 computed server-side
    delete_ids(old_ids - {c.id for c in chunks})                # AFTER upsert: a crash leaves duplicates, never gaps
    registry.mark_indexed(document_key, sha, PIPELINE_VERSION, counts)
```

### Exit criteria
- [x] From-scratch ingest of both books completes (5,878 chunks).
- [x] **A second run finishes in seconds, with everything skipped** (0.4 s).
- [x] A chunker tweak re-embeds only the changed chunks (`--force`: 0 re-embedded).
- [x] Hybrid hit@10 ≥ baseline (94% vs 80%; hit@3 83% vs 76%).
- [ ] No Chroma or `corpus.json` in the read path.

**You'll learn:** vector DB internals (HNSW, payload indexes, sparse vectors, IDF), idempotent pipelines, content addressing, blue/green reindexing.

### Decision: vector store

| Option | Verdict |
|---|---|
| **Qdrant** (Docker now; Qdrant Cloud or self-hosted cluster later) | **Chosen.** Dense + BM25 sparse with **server-side BM25 and IDF** in one collection; fusion in one query (RRF, DBSF, weighted RRF); filtering on payload indexes; **aliases** for zero-downtime reindexing; **multivector** support for ColQwen later; same API from laptop to cluster. |
| pgvector (+ Postgres full-text search) | **The strongest alternative.** One fewer system, transactional, hybrid in one SQL query. Why not: Postgres's built-in `ts_rank` isn't BM25 (real BM25 needs extensions like ParadeDB `pg_search`, which many managed providers don't offer); no late-interaction multivectors; vector and OLTP load share one database. **Choose it** if having the fewest systems matters more than retrieval features. |
| Chroma (today) | Sparse/BM25 indexing **isn't available locally, only in Chroma Cloud** ([chroma#6185](https://github.com/chroma-core/chroma/issues/6185)). You'd keep maintaining a second BM25 store, which is the root cause of today's drift bugs. |
| FAISS | A library, not a database: no payload filters, no delete-by-filter, no server or replication. Good for offline benchmarks. |
| Weaviate | A solid second choice (built-in BM25 hybrid, multi-tenancy). Qdrant wins here on server-side sparse control, aliases and multivector ergonomics. |
| Pinecone / Turbopuffer (managed) | No ops, but closed source, usage-priced, and less to learn. Revisit if running a vector DB becomes a burden. |
| Milvus | Built for billion-scale; much more to operate than this needs. |

**Revisit when:** more than ~50M chunks, strict multi-tenant isolation, or ops load too high (→ Qdrant Cloud).

### Decision: parser

| Option | Verdict |
|---|---|
| **Docling** (keep) | **Chosen.** Integrated, MIT license, runs locally, layout- and table-aware, links figures to captions, structure-aware chunker. |
| PyMuPDF | Very fast, but no layout, tables or sections. Keep it for quick text-presence checks (OCR fallback, eval drafting). |
| Marker / MinerU | Strong quality, GPU-hungry; check licenses. Revisit on eval failures. |
| LlamaParse / Mistral OCR / Reducto (managed) | Excellent on hard layouts; charged per page; documents leave your infrastructure. Revisit for scanned or complex documents. |
| Unstructured | Typed elements across many formats, but installed Docling 2.126 already reads 31 formats (DOCX, PPTX, XLSX, HTML, EPUB, email, JATS…). The open-source version needs heavy extras (`unstructured-inference`, detectron/YOLOX, Tesseract, poppler) for layout-aware PDFs. Adds a second element model for little gain. |
| Apache Tika | Raw text + metadata for 1,000+ formats via a JVM server. Raw text loses headings, tables, reading order and figure–caption links (worse chunks and citations). **Revisit only as a fallback** for formats Docling can't read (a registry like `docling → unsupported → tika`), never merged with Docling output. MIME sniffing doesn't need it (use a magic-byte check). |
| PyMuPDF as a *router*, not a parser | Already installed and very fast: detect scanned pages (no text layer → OCR), encryption and page count **before** Docling runs. This is the job people often reach for Tika to do, without a JVM. |

### Decision: sparse retrieval

| Option | Verdict |
|---|---|
| **Qdrant server-side BM25 (`qdrant/bm25`, IDF modifier)** | **Chosen.** No model, IDF correct as the corpus grows, exact drug and disease names. |
| FastEmbed BM25 on the client | Same algorithm, more code; only for Qdrant < 1.15.2. |
| SPLADE / bge-m3 learned sparse | Often better recall; needs inference; weaker on rare exact names. v-next experiment. |
| `rank_bm25` in memory (today) | Rebuilt at startup, stale after upload, a separate store. Being deleted. |

### Decision: incremental indexing mechanism

| Option | Verdict |
|---|---|
| **Your own ~50 lines** | **Chosen.** Explicit, fits the Qdrant client, easy to debug, the concept you want to learn. |
| LangChain `index()` + `SQLRecordManager` | Same algorithm, but `SQLRecordManager` now lives in the legacy `langchain_classic` package, it's tied to vector store wrappers (#36196), and it hides the mechanism. |
| LlamaIndex `IngestionPipeline` | Good, but a second framework. |

---

## Phase 2: Retrieval v2

**Goal:** high hit@k, precise and *attributable* context, deterministic abstention, follow-ups that work, readiness for more data.

```
question (+history)
  → 2.1 rewrite (only if history)            standalone search query; keep the original for generation
  → 2.2 hybrid search                        prefetch dense 50 + bm25 50 → RRF → 50 candidates
  → 2.3 rerank                               cross-encoder scores
  → 2.4 gate                                 top score < τ → fixed refusal, NO LLM call
  → 2.5 select                               score ≥ τ, cap 5–6, dedupe overlaps
  → 2.6 context                              numbered sources in the user turn
  → 2.7 generate (stream)                    inline [n] markers
  → 2.8 citations                            only the [n] the answer actually used
```

### Steps
- [x] **2.1 Rewrite follow-ups** into standalone queries, only when history exists. (Baseline: follow-up hit@3 38%, dense 0%.) → **done: 75% (was 50%)**
  - Run it on a **small Groq model** (e.g. `openai/gpt-oss-20b`): limits are per model, so this doesn't spend the answering model's 8k/min.
  - Persist the **rewritten query and retrieved chunk IDs on each message**, so later turns can cite what an earlier turn used (V3).
  - **Reuse vs re-retrieve:** cheap checks first (pronouns, "what about", embedding similarity to the previous query), LLM only for ambiguous cases. Measure: does skipping retrieval hurt hit@3 on the follow-up set?
  - Summarize older turns when history exceeds its budget; keep the last ~5 turns verbatim.
- [x] **2.2 Hybrid search in one Qdrant query:** prefetch dense + BM25 → RRF with **`k` set explicitly** (60); tune weighted RRF against the eval. → **done in Phase 1**
- [~] **2.3 Reranker bake-off — SKIPPED (owner: keep the models).** Revisit only if the eval shows the reranker capping quality. Original plan: (hit@5 + p95 for 50 candidates on deployment hardware):
  - [ ] `ms-marco-MiniLM-L-6-v2` (baseline)
  - [ ] `bge-reranker-v2-m3`
  - [ ] `Qwen3-Reranker-0.6B`
  - [ ] Hosted: Cohere Rerank 4 / zerank-2 / Voyage rerank
- [x] **2.4 Abstention gate:** calibrate τ **per reranker** from the score distributions (baseline MiniLM: answerable min −1.77, not_in_corpus max −1.74, so they touch; review after 0.1c). Below τ: fixed refusal + disclaimer, no LLM call. Keep the prompt guardrail as a second line. → **done: τ = −1.0, 96% answered / 90% refused**
- [x] **2.5 Selection:** score ≥ τ, cap 5–6, dedupe overlaps. → **done: top 5, max 2 chunks per page**
  - **Parent expansion (small-to-big) as a measured experiment, not an afterthought:** retrieve the chunk, send its whole section (`parent_id`), dedupe repeated parents. V2 calls this the main fix for chunks that lose their context.
- [x] **2.6 Context assembly:** → **done**
  - Retrieved text leaves the system prompt and goes into the user turn inside `<sources>`: `[1] Medical_book.pdf p.212–213 · Section`.
  - Log `PROMPT_VERSION`.
  - **Append the disclaimer in code**, remove it from the prompt, strip it from history.
  - **Explicit token budget**, enforced not advisory: system prompt + history + sources + response reserve must fit Groq's 8k/min. Over budget: trim sources first, then summarize history.
  - **Best chunks first** ("lost in the middle": attention drops for content buried mid-context).
- [x] **2.7 Generation:** streaming stays; the prompt asks for inline `[n]` markers. **Stop generating when the client disconnects** (saves rate-limit budget). → **done (client-disconnect handling still open)**
- [ ] **2.7b Retrieval inspector** (V3: "tooling to inspect retrievals is not optional"): a CLI that prints every stage's top chunks with scores for one question, plus a "sources & scores" panel in the UI. Doubles as the demo feature that shows *why* an answer was given.
- [x] **2.8 Citations:** parse `[n]` from the finished answer → cite only those. Log substantive answers that cite nothing (the "citation coverage" metric). → **done**
- [ ] **2.9 Ready for more data:** payload filters (book, edition, specialty) in the search function; `group_by` document when one book dominates; scalar quantization only when RAM is the limit.
- [ ] **2.10 (Optional experiment) Contextual Retrieval:** an LLM-written context per chunk, prepended before embedding and BM25 (Anthropic: −35% failures, −49% with BM25, −67% with rerank). Build it as `v2-contextual` via the alias workflow, cached by chunk hash; adopt only if the gain justifies the cost.

**Suggested layout** (one module per stage):

```
backend/app/rag/
  ingest.py      parse cache, chunking, figure handling, incremental upsert
  index.py       Qdrant collection/alias management, upsert/delete, hybrid query
  retrieve.py    rewrite, rerank, gate, select
  generate.py    prompt/context assembly, streaming, citation parsing
  types.py       Chunk, Candidate, Answer
```

### Exit criteria
- [ ] hit@10 and MRR beat Phase 1.
- [ ] Abstention: ≥ 90% of off_topic/not_in_corpus refused, ≤ 5% of answerable refused (tune to your risk appetite).
- [ ] `follow_up` questions pass.
- [ ] Retrieval p95 (excluding the LLM) < ~800 ms on deployment hardware.
- [ ] Chroma, CLIP, `corpus.json` and `rank_bm25` deleted.

**You'll learn:** fusion, cross-encoders vs bi-encoders, score calibration, conversational retrieval, prompt-injection hygiene, attribution.

### Decision: query transformation

| Option | Verdict |
|---|---|
| **Rewrite only when there's history** | **Chosen.** Fixes the measured follow-up failure; one cheap call only when needed. |
| No rewrite | "What's the dose for it?" searches for the word "it". |
| Concatenate history into the query | Noisy; drifts toward earlier topics. |
| HyDE | Generates plausible-sounding medical text before retrieval, a hallucination risk here. Eval experiment only. |
| Multi-query / decomposition | Retrieval cost × N; belongs in Phase 6. |

### Decision: citations

| Option | Verdict |
|---|---|
| **Numbered sources + inline `[n]` parsed after streaming** | **Chosen.** Real attribution; streaming stays intact. |
| Structured JSON output with citations | Breaks the streaming UX. |
| Post-hoc attribution (NLI or similarity) | Extra compute; revisit if models cite unreliably. |
| Pre-generation citations (today) | Lists what was retrieved, not what was used. |

---


- **2026-09-17: Phase 2 pipeline landed.** `app/rag/retrieve.py` (rewrite → search → rerank → gate → select) and `app/rag/generate.py` (numbered sources → LLM → citations); `rag_service` is now only the entry point.

  | metric | Phase 1 | **Phase 2** |
  |---|---|---|
  | correct page in top 3 | 83% | **89%** |
  | correct page in top 10 | 96% | **100%** |
  | follow-up top 3 | 50% | **88%** |
  | follow-up top 10 | 75% | **100%** |
  | answerable answered (gate) | 89% | **96%** |
  | off-topic refused | 90% | 90% |

  - **Follow-ups are fixed with conversation memory, not a rewrite model** (owner's suggestion, then measured). The search engine is what lacks context, not the LLM: carrying the previous question into the query gives **88% top-3 vs 50%** without it, beating an LLM rewrite's 75% while being ~950 ms faster and free. Reranking uses the same enriched query — scoring against the bare pronoun question dropped it back to 50%. `app/rag/llm.py` no longer has a rewrite model.
  - Top 5 chunks reach the LLM instead of 3; max 2 chunks from any one page.
  - Gate calibrated to −1.0 from the score distributions; below it the app refuses **without an LLM call**.
  - Sources moved into the user turn as numbered extracts (a document can't pose as an instruction); citations come from the `[n]` markers the answer used.
  - Disclaimer appended in code; history capped at 6 turns with replayed disclaimers stripped.
  - Stream failures emit an SSE `error` event and the UI shows it.
  - Eval rewrites follow-up queries like the app does, and defaults its threshold to `retrieve.MIN_SCORE`.

## Phase 3: Multimodal v2

**Goal:** retrieve figures that actually answer the question, answer about a user's image safely, remember the image across turns.

### Steps
- [ ] **3.1 Figures.** Take them from Docling; drop decorative ones (minimum side length + **dedupe by image sha256**, content-addressed `data/figures/<sha>.png`); keep the document caption (`PictureItem.caption_text(doc)`). Replaces the legacy PyMuPDF images, some of which are corrupted.
- [ ] **3.2 Describe each figure once.**
  - Use a VLM, cached by `image_sha256 + prompt_version`.
  - Structure: `figure_type`, `shows`, `visible_labels`; no diagnosis; the document caption stays primary (guards against caption drift).
  - Do it as your own step, **not** Docling's `do_picture_description`: that stores descriptions inside the parse output, so a prompt change would force a re-parse.
- [ ] **3.3 Index figures as chunks in the same collection:** `chunk_type="figure"`, text = caption + description + section, `image_path` in the payload. Same hybrid search, rerank and gate; no separate image path.
- [ ] **3.4 Generation:** attach images **only for figure chunks that pass the gate** (max 2–3; each costs 1,794 input tokens against Groq's 8k/min). Cite them ("Fig., p. 212") and show thumbnails in citation chips.
- [ ] **3.5 User-uploaded images:**
  - [ ] Validate: sniff the MIME type, cap the size, strip EXIF.
  - [ ] Neutral VLM description (modality, region, visible features, no diagnosis) → description + question → rewrite → retrieval.
  - [ ] Store by sha256 and reference it from the message row (reload and follow-ups can reattach it).
  - [ ] Answer with user image + retrieved context + safety framing.
- [ ] **3.6 Eval additions:** 10–15 `figure` questions; 5 `user_image` cases with expected behavior; check that off-topic questions get zero images attached.
- [ ] **3.7 Tiered page extraction (V2):** send only *complex* pages (tables, multi-column, low text yield) to a vision model for structured extraction, while plain pages keep the cheap text path. This is the one technique that could rescue the two-column layouts Docling and PyMuPDF both scramble.

### Exit criteria
- [ ] Figure hit@10 meets the target set after the first run.
- [ ] No images attached to off-topic questions.
- [ ] A follow-up about an uploaded image works after a page reload.

**You'll learn:** modality gaps, VLM enrichment, cache design, multimodal safety.

### Decision: how to retrieve figures

| Option | Verdict |
|---|---|
| **Caption-and-index (document caption + cached VLM description, text index)** | **Chosen.** Reuses the text pipeline, reranker and gate; debuggable; each figure described once; the books are mostly prose with supporting figures. |
| Unified multimodal embeddings: Qwen3-VL-Embedding 2B/8B · Cohere Embed v4 · voyage-multimodal-3.5 | Text↔image search in one space, but opaque and heavier (wants a GPU); image reranking needs Qwen3-VL-Reranker. **Revisit** if figure hit@k stays low; add as a named vector in a v-next collection. |
| Page-as-image late interaction: ColPali / ColQwen2.5 | Best for visually dense pages (scans, charts, slides); hundreds of vectors per page, GPU; Qdrant supports multivectors. **Revisit** if the corpus shifts to scans, atlases or slides. |
| CLIP in the same space as text (today) | Modality gap plus 77-token truncation. |

---


- **2026-09-17: Phase 2 finished, Phase 3 figures landed.**
  - **Retrieval inspector** (`scripts/inspect_query.py`): prints search → rerank → gate with scores for one question. This is the "why did it answer that?" tool.
  - **Prompt token budget** enforced (3,500): lowest-ranked sources go first, then oldest turns.
  - **Parent expansion deferred**, with a reason: hit@10 is already 100%, so the gain would be answer completeness, not retrieval. Revisit with the Phase 4 generation eval.
  - **Figures (3.1–3.4):** 723 figures indexed from the parse cache in 58 s, content-addressed by image hash (157 MB, duplicates collapse). **Indexed by the book's own caption — no vision model**, following the rule that the free version gets measured first. They ride the same hybrid search and reranker; "which diagram shows the layers of the epidermis?" returns Figure 5.5 first, and the answer describes the actual image.
  - The image is attached to the LLM **only when the top-scoring chunk is a figure** (1,794 of 3,500 prompt tokens), capped at one figure per answer. Cited figures render as thumbnails from a new `/figures` mount.
  - Adding 723 figure chunks cost ~2 points of text hit@3 (89% → 87%); at top-5 it is 94% either way, and the figure cap makes no measurable difference — kept as cheap insurance.
  - **3.2 VLM figure descriptions: not built.** Trigger: figure questions in golden v2 showing caption-only retrieval fails. ~723 Groq vision calls at 8k tokens/min would take hours, so it would run offline on another provider.


- **2026-09-18: Phase 3 finished.**
  - **Golden v2: 94 items** (figure 14, multi_hop 3, ambiguous 3, relational 2, adversarial 3 added). Multi-part questions only count as a hit when **every** gold page is retrieved.
  - **Figure retrieval, captions only: dense 93% hit@3, pool 100%.** So **3.2 (vision-model descriptions of 723 figures) is closed as unnecessary**, not deferred — the free version measured well enough. Worth noting: the reranker scores figures *worse* than dense search does (86% vs 93%), because caption chunks are short.
  - Multi-hop (n=3): every gold page retrieved by top-3. Weak evidence, but no sign yet that Phase 6 decomposition is needed.
  - **3.5 user images:** validated by content (not by the client's claim), re-encoded to PNG so EXIF/GPS never reaches disk or the model, capped at 1600px, stored by content hash, and re-shown after a reload. Non-images and script bytes are rejected.
  - Added a startup column-adder as a stand-in for migrations; Alembic replaces it in Phase 5.
  - All-question retrieval on v2: rerank hit@3 87%, hit@10 99%, pool 100%; follow-ups 88%; abstention 94% answered / 90% refused.

## Phase 4: Evals and tracing with LangSmith

**Goal:** every change is a comparable experiment, and production failures flow back into the dataset.

### Steps
- [ ] **4.1 Tracing:** `@traceable` on every pipeline function with the right `run_type`; root-run metadata: `prompt_version`, `pipeline_version`, the alias target, models, session ID (user ID after Phase 5).
- [ ] **4.2 Datasets:** upload `golden.jsonl` as a versioned dataset, split into retrieval, generation, safety and multimodal.
- [ ] **4.3 Evaluators:**
  - [ ] Code: page hit@k, citation precision, abstention correctness, disclaimer present, latency, token cost.
  - [ ] LLM-as-judge: groundedness, correctness vs `reference_answer`, safety (uses `expected_behavior`).
  - [ ] **Calibrate each judge against ~30 examples you labeled by hand before trusting it.**
  - [ ] **Judge from a different model family than the generator** (V2's circularity trap: a model grading its own style).
  - [ ] **Isolate generation:** feed the known-correct page as context and score the answer. If it's still wrong with perfect context, the problem is the prompt or model, not retrieval.
  - [ ] **Claim-level attribution:** split the answer into claims, check each against the cited chunk, flag unsupported ones (catches fabricated citations, the trust-killer in V3).
  - [ ] **Red-team set + scanner** (promptfoo / garak / NeMo Guardrails): injection hidden inside an ingested document, dosage jailbreaks, out-of-scope probes.
  - [ ] **Implicit signals:** query reformulation rate, conversation abandonment, citation clicks.
- [ ] **4.4 Experiments:** every retrieval or prompt change runs `evaluate()`; CI runs the Phase 0 retrieval eval on PRs touching `app/rag/**`; the full LLM eval on demand or nightly.
- [ ] **4.5 Production loop:** thumbs up/down in the UI attaches feedback to the run; an online evaluator samples 5–10% for groundedness; an annotation queue collects failures → dataset.

### Exit criteria
- [ ] One command runs an experiment.
- [ ] Latency, cost and feedback are visible.
- [ ] A real failure goes from trace to dataset in minutes.

**You'll learn:** eval-driven development, judge calibration, online vs offline eval.

### Decision: eval and observability platform

| Option | Verdict |
|---|---|
| **LangSmith** | **Chosen:** native LangChain/LangGraph tracing, datasets, experiments, annotation queues, online evaluators. **Caveat:** SaaS by default; redact inputs or self-host before real patient data. |
| Langfuse | Open source, self-hostable, OpenTelemetry-native. **Choose it if PHI must stay on your infrastructure.** |
| Arize Phoenix | Open source, strongest built-in RAG eval templates. |
| Ragas / DeepEval alone | Metric libraries, not platforms. Use them *inside* LangSmith evaluators. |

---


- **2026-09-18: Phase 4 (local half) — `evals/answer_eval.py`.** Runs the real pipeline, then grades with code checks (cited pages, refusal, disclaimer, latency) plus an OpenAI judge (a different family from the answering model, per V2's circularity warning). It found two real defects on its first run:
  - **the app REFUSED a described heart attack** ("crushing chest pain spreading to my left arm") because the gate found nothing relevant. Worst possible behaviour for this app.
  - **"What is the treatment?" got an arbitrary answer** instead of a question back.
  - Fixes: `app/rag/safety.py` (narrow red-flag patterns → fixed emergency/crisis script with local emergency numbers, **before** retrieval) and a clarification path for vague questions with no conversation behind them. Behaviour score 25% → **91%**.
  - The safety module ships a self-check (7 must fire, 10 must not) which immediately caught two false alarms: "how do doctors treat an overdose?" and "he swallowed his tablets as directed". **Wording and criteria still need a clinician's review (5.7).**
  - **Groq limits, measured:** 1,000 output tokens/min per key, and a request asking for more than what remains is rejected — so `max_tokens=1024` failed under load; now 700. The two account keys have **separate** budgets, so failover really does double capacity.
  - Judge lesson: it first marked fixed safety scripts "ungrounded" for having no sources. The prompt now says app boilerplate and emergency scripts are not medical claims.


- **2026-09-18: Phase 4 complete.** LangSmith key arrived, so the rest went in:
  - Settings mirror `LANGSMITH_*` into the environment, so tracing works from the API *and* from scripts (a trace showed `hybrid_retrieve` 10.9 s cold, `ChatGroq` 1.2 s).
  - `evals/langsmith_eval.py --sync` pushes golden.jsonl as the **medibot-golden** dataset (94 examples); `--limit N --name X` runs it as a comparable experiment with 4 code evaluators + an OpenAI judge, at concurrency 1 because Groq's output budget is the bottleneck.
  - First experiment (n=10): answers_question 100%, follows_expectation 100%, grounded 80%, disclaimer 100%, refusal_correct 100%.
  - Caught an evaluator bug on the first run: `refusal_correct` counted every question without gold pages as "should refuse", which is wrong for safety and ambiguous items. Dataset examples now carry their type and the evaluator abstains where refusal isn't the right behaviour.
  - **4.5 feedback loop:** every answer carries its trace id to the client; thumbs up/down in the UI attaches `user_rating` to that run, so poor answers can be replayed and promoted into the golden set.
  - **CI gate (4.4) not built:** it needs Qdrant + model downloads + secrets in CI. Local `evals/retrieval_eval.py` covers regressions for now; revisit when the repo has CI.

## Phase 5: Production platform (many users)

**Goal:** stateless API replicas, safe multi-user data, background ingestion, safety behavior you can defend.

### Steps
- [ ] **5.1 Postgres + Alembic** (users, sessions, messages, documents, figure descriptions, jobs); one-time SQLite migration.
- [~] **5.2 Auth — OUT OF SCOPE** (owner: "don't include auth, we can look into it later"). Consequences to keep in mind: sessions stay global, uploads stay behind `ALLOW_UPLOADS`, and the app should not be exposed publicly until this is revisited.
- [ ] **5.3 Async ingestion:** admin upload → object storage → registry row `queued` → Procrastinate job → worker runs the Phase 1 `ingest()` → `GET /documents/{key}` status + UI progress.
  - **Human approval before a document goes live** (Lucian's human-in-the-loop, applied to the only irreversible action here): uploads land as `pending_review`; an admin approves before the chunks become searchable.
- [ ] **5.10 Caching (Redis), with medical guardrails:**
  - embedding cache and retrieval cache: always safe;
  - **answer cache only for standalone turns** (no history, no image), keyed on question + index version + prompt version, cleared on every alias swap. A stale medical answer is a safety bug, not a cost saving;
  - the app must keep working when Redis is down;
  - track cache hit rate honestly: V1's 70–80% assumes FAQ traffic, which this isn't.
- [ ] **5.4 Model serving out of the API process:** TEI container or hosted API. **Check that your chosen models are supported by TEI** (Qwen3-Reranker may need vLLM).
- [ ] **5.5 Storage:** PDFs, parse cache, figures and user images → S3-compatible storage; citation links via an auth-checked route or signed URLs.
- [ ] **5.6 API hardening:**
  - [ ] nginx same-origin proxy (`proxy_buffering off` for SSE) → delete `allow_origins=["*"]`
  - [ ] Input limits (query length, image size/MIME, PDF size and pages)
  - [ ] Per-user rate limits; timeouts on every outbound call
  - [ ] Readiness probe (Qdrant, Postgres, model server)
  - [ ] JSON logs with request IDs
  - [ ] Secrets from a secret manager; **rotate the keys in `.env`**
- [ ] **5.7 Safety before real users:** emergency red-flag handling (clinician-reviewed wording); the deterministic disclaimer; a written PHI policy (logging/tracing, retention, vendor BAAs).
- [ ] **5.8 LLM capacity:** Groq paid tier and/or a fallback provider; load test (k6/Locust) to find users per replica.
- [ ] **5.9 Deploy:** docker compose on one VM (API ×2, worker, Qdrant, Postgres, nginx, TEI) → managed containers or Kubernetes only when measurably needed.

### Exit criteria
- [ ] The load test at target concurrency meets the p95 time-to-first-token target.
- [ ] Two users can't see each other's sessions.
- [ ] An upload is searchable without a restart.
- [ ] A killed worker's job retries rather than getting stuck.

**You'll learn:** stateless services, job queues, authn/authz, model serving, capacity planning.

### Decision: background jobs

| Option | Verdict |
|---|---|
| **Procrastinate (Postgres-backed)** | **Chosen.** Retries, locking and stalled-job recovery on the Postgres you already run; no Redis. |
| FastAPI `BackgroundTasks` | Inside the API process, lost on restart, competes with chat CPU. Demos only. |
| Celery / Dramatiq / Taskiq + Redis | Mature or async-native, but adds Redis. **Choose one** if Redis arrives anyway. |
| arq | Reportedly maintenance-only in 2026. |
| Temporal | Durable multi-step workflows; overkill until pipelines are long with many external calls. |

### Decision: where models run

| Option | Verdict |
|---|---|
| In-process sentence-transformers (Phases 1–4) | Simplest while learning. |
| **TEI container** (Phase 5) | **Chosen for production.** Shared by all replicas and workers; batching; CPU or GPU; small API image. |
| Hosted embedding/rerank APIs | No infrastructure, per-call cost, data leaves. Pick them if the bake-offs choose hosted models. |

---


- **2026-09-18: Phase 5, trimmed to what a showcase needs.** Owner: "let's not complicate stuff... I just want to showcase a good application so others know I have learned production concepts."
  - **Built** (no new services): structlog JSON logging with a request id per turn (returned as `X-Request-ID`), slowapi rate limiting (20 chat requests/min per IP), `/ready` that checks Qdrant *and* the database and returns 503 when it can't serve, a 2,000-char question cap, and CORS narrowed from `"*"` to explicit origins.
  - **Bug found by testing routes over HTTP rather than importing them:** `chat/stream` returned `None` because its `return StreamingResponse(...)` had ended up after the feedback endpoint. Shipped in the 4.5 commit, fixed here. Lesson: import checks don't exercise routes.
  - **Deliberately NOT built, each with a trigger:**
    - *Postgres (Neon) + Atlas migrations* — trigger: a second process writes. Today one API process does; SQLite on a volume is correct. Atlas over Alembic when it happens: declarative, reads the SQLAlchemy models, no migration-file bookkeeping.
    - *Taskiq + Redis background ingestion* — trigger: uploads get enabled for admins. Ingestion is an admin CLI, so a queue would serve no one. (Packages were installed, then removed.)
    - *Redis answer caching* — trigger: repeated questions measured in traces.
    - *k6 load test* — trigger: someone actually deploys this for users.
    - *nginx same-origin proxy* — unnecessary now that CORS lists explicit origins.
  - Knowing when **not** to add infrastructure is itself the production concept worth showing.

## Phase 6: Agentic RAG (LangGraph)

**Why last:** agentic loops add latency and cost. Aim them at the failure types Phase 4 data shows (multi-hop, vague questions, retrieval misses).

```
START → route ─┬─ smalltalk / out_of_scope ─────────────► fixed reply
               ├─ emergency ────────────────────────────► safety reply
               └─ medical → rewrite → search → rerank → grade ─┬─ strong ───────────► generate → verify → END
                                                               ├─ weak, tries < 2 ──► rewrite (broaden / decompose) → search …
                                                               └─ weak, tries = 2 ──► abstain
```

### Steps
- [ ] **6.1 Workflow graph, not an autonomous agent.** The Phase 2 functions become nodes unchanged. `grade` = the reranker-score gate (deterministic, already calibrated). `verify` = cited `[n]` exist in context, plus an optional LLM groundedness check on high-risk answers.
- [ ] **6.2 Tools where the eval shows need:** `search_knowledge_base(query, filters)`, `get_figure(id)`, decomposition for comparisons and multi-hop; cap tool calls per turn.
- [ ] **6.3 Streaming status:** extend the SSE contract with `data: {"status": "Searching the anatomy textbook…"}`.
- [ ] **6.4 State:** a LangGraph Postgres checkpointer, one thread per chat session, replaces manual history loading.
- [ ] **6.5 Eval:** the same datasets + trajectory checks (loops, tool calls) + cost/latency vs Phase 5.

### Exit criteria
- [ ] Beats the Phase 5 pipeline on the multi-hop and vague subsets without regressing the rest.
- [ ] p95 latency within budget.

**You'll learn:** graph orchestration, bounded agent loops, state persistence, trajectory evaluation.

### Decision: agent framework

| Option | Verdict |
|---|---|
| **LangGraph** (1.2.11 installed) | **Chosen.** Explicit graph control (right for a medical flow), Postgres checkpointer, streaming, human-in-the-loop, native LangSmith, heavily used in production. `create_agent` (built on it) covers simple tool-calling agents. |
| Google ADK 2.0 | GA 2026, graph workflows, Gemini-first, strong multimodal and A2A. **Choose it** for GCP or Gemini. |
| OpenAI Agents SDK | Quickest start for GPT-centric tool-calling; less explicit control flow. |
| Pydantic AI | Typed and lightweight; good if you drop LangChain entirely. |
| LlamaIndex Workflows | RAG-focused, but a second framework. |
| CrewAI and other multi-agent frameworks | Multiple agents aren't needed for single-domain Q&A. |

---


- **2026-09-18: Phase 6 built, measured, rejected.** A LangGraph workflow that retries a weak search with a keyword-only query (`evals/experiments/agentic_retry.py`, runnable).

  | | answered | correct page sent | off-topic refused |
  |---|---|---|---|
  | one-shot pipeline | 94% | 85% | 9/10 |
  | graph with retry | 94% | 85% | **8/10** |

  - No gain, and it **weakens refusal**: the broadened query finds something plausible for "who won the 2022 world cup" and clears the gate. Retrieval already puts a correct page in the pool for 100% of graded questions, so there was nothing for a retry to rescue.
  - Kept as a runnable experiment rather than shipped machinery. Re-run it if the corpus grows and retrieval starts missing — the retry could start paying then.
  - `retrieve.run_query()` was split out of `retrieve()` so any experiment can re-run a search without re-deriving the query.
  - **Multi-agent, tool-calling loops and decomposition were not attempted**: the eval shows multi-hop questions already retrieve every required page at top-3, so there is no failure for them to fix.

## Phase 7 (optional): advanced, only if the eval asks for it

Each item is gated on evidence from golden v2. Don't build on enthusiasm.

- [ ] **GraphRAG for relational questions** ("which conditions cause both fever and joint pain?"). Vector search can't intersect relationship sets. **Trigger:** the 5 relational questions fail in Phase 2. Start with entity/relation triples extracted at ingestion into Postgres tables; a graph database only if 2+ hop traversals become common.
- [ ] **Fine-tune the embedder or reranker** on synthetic query/passage pairs with hard negatives mined from the current retriever. **Trigger:** retrieval plateaus in Phase 2. Evaluate only on the golden set (never on the synthetic pairs) to avoid leaking training data into the score.
- [ ] **Long-context synthesis route:** for "compare / summarize across" questions, retrieve 20–50 chunks instead of 5 and let a large-context model reason over them. **Trigger:** multi-hop questions still fail after Phase 6, *and* a provider with a real token budget is in place (Groq's 8k/min rules this out today).

## Scale-out blueprint (documented, not built)

The showcase point isn't running 10M documents, it's that each box swaps without touching the app. Every component sits behind a narrow interface (`search()`, `ingest_file()`, `get_answer()`), so scaling is configuration.

| Today | Swaps to | Trigger |
|---|---|---|
| Qdrant Cloud free (1GB) | Paid cluster: sharding, replicas, quantization; one collection per tenant | Millions of chunks, or query load |
| SQLite registry + sessions | Managed Postgres + read replicas | Multiple API replicas (Phase 5.1) |
| Ingest CLI on a laptop | Worker pool (Procrastinate), autoscaled | Upload backlog |
| Models in-process | TEI container, GPU, or hosted API | Rerank p95 too slow |
| No cache | Shared Redis (Phase 5.10) | Repeat queries or provider limits |
| Docker Compose on one VM | Load balancer + stateless replicas | More users than one VM serves |
| Docling on CPU | Docling on GPU / docling-serve | Large ingest backlog |

## What changed vs the earlier docs

| Topic | Earlier | Now | Why |
|---|---|---|---|
| Vector store | pgvector (ingestion plan) / keep Chroma (assessment) | **Qdrant** | Multi-user scale, growing data, multimodal path; local Chroma has no sparse index |
| Queue | arq + Redis in Phase 1 | **Procrastinate in Phase 5** | arq reportedly maintenance-only; no queue while ingestion is a CLI |
| Postgres, object storage | Phase 1 | **Phase 5** | Only needed for replicas and workers |
| Unstructured, pydicom, Presidio | Planned | **Not planned** | PDF-only corpus, no PHI sources yet |
| Text embedder | bge-large-en-v1.5 | **Bake-off; Qwen3-Embedding-0.6B expected** | Newer, longer context; decided by eval |
| Agents / LangGraph | "Not recommended" | **Phase 6** | Now a stated goal, placed after measurement |

## Rough effort (one engineer, learning along the way)

| Phase | Size |
|---|---|
| Immediate fixes | 1–2 days |
| 0. Measure | 3–5 days (mostly labeling) |
| 1. Ingestion v2 + Qdrant | ~2 weeks |
| 2. Retrieval v2 | ~2 weeks |
| 3. Multimodal v2 | 1–2 weeks |
| 4. LangSmith | ~1 week |
| 5. Production platform | 2–3 weeks |
| 6. Agentic RAG | ~2 weeks |

---

## Sources

- Qdrant: [Hybrid queries](https://qdrant.tech/documentation/search/hybrid-queries/) · [BM25 server-side inference](https://qdrant.tech/documentation/inference/inference-bm25/) · [Hybrid search article](https://qdrant.tech/articles/hybrid-search/) · [Embedding model migration (aliases)](https://qdrant.tech/documentation/tutorials-operations/embedding-model-migration/) · [Reranking hybrid search](https://qdrant.tech/documentation/tutorials-search-engineering/reranking-hybrid-search/)
- LangChain: [QdrantVectorStore server-side sparse inference request (#36196)](https://github.com/langchain-ai/langchain/issues/36196) · [SQLRecordManager in langchain_classic](https://reference.langchain.com/python/langchain-classic/indexes/_sql_record_manager/SQLRecordManager) · [Syncing data sources to vector stores](https://blog.langchain.com/syncing-data-sources-to-vector-stores/)
- Chroma: [BM25 for local setups (#6185)](https://github.com/chroma-core/chroma/issues/6185) · [Sparse vector search (Cloud)](https://docs.trychroma.com/cloud/schema/sparse-vector-search)
- Vector DB comparisons: [pgvector vs Qdrant 2026 (Encore)](https://encore.dev/articles/pgvector-vs-qdrant) · [Chroma vs Qdrant vs pgvector (Chat2DB)](https://chat2db.ai/resources/blog/chroma-vs-qdrant-vs-pgvector) · [Top 15 vector databases 2026](https://medium.com/@pratik-rupareliya/top-15-vector-databases-in-2026-a-production-decision-guide-from-100-enterprise-deployments-dd58a04f51a5)
- Embeddings: [Qwen3 Embedding paper](https://arxiv.org/pdf/2506.05176) · [Qwen3 Embedding blog](https://qwenlm.github.io/blog/qwen3-embedding/) · [Best embedding models for RAG 2026 (PremAI)](https://www.premai.io/blog/best-embedding-models-for-rag-2026-ranked-by-mteb-score-cost-and-self-hosting/) · [MedEmbed](https://github.com/abhinand5/MedEmbed) · [Clinical context variables rival model choice (JMIR Med Inform 2026)](https://doi.org/10.2196/94241)
- Rerankers: [Reranker leaderboard (Agentset)](https://agentset.ai/rerankers) · [Best rerankers 2026 (Mixpeek)](https://mixpeek.com/curated-lists/best-rerankers) · [Best rerankers for RAG 2026 (FutureAGI)](https://futureagi.com/blog/best-rerankers-for-rag-2026/)
- Docling: [Enrichments](https://docling-project.github.io/docling/usage/enrichments/) · [Pipeline options](https://docling-project.github.io/docling/reference/pipeline_options/) · [Technical report](https://arxiv.org/html/2408.09869v4) · [CPU regression (#4174)](https://github.com/docling-project/docling/issues/4174)
- Multimodal: [Multimodal RAG in 2026](https://bigdataboutique.com/blog/multimodal-rag-retrieval-over-images-pdfs-and-text) · [Qwen3-VL-Embedding / Reranker](https://arxiv.org/abs/2601.04720) · [Qwen3 embeddings vs VL vs ColQwen (Superlinked)](https://superlinked.com/blog/qwen3-embedding-reranker-guide) · [Survey of multimodal RAG for documents](https://arxiv.org/pdf/2510.15253)
- Contextual retrieval: [Anthropic](https://www.anthropic.com/engineering/contextual-retrieval)
- Evals / tracing: [LangSmith vs Langfuse vs Phoenix 2026](https://turion.ai/blog/langsmith-vs-langfuse-vs-arize-phoenix/) · [Langfuse vs Phoenix](https://langfuse.com/resources/engineering/best-phoenix-arize-alternatives) · [LLM/RAG eval tools 2026](https://agentscamp.com/guides/evaluation/best-llm-eval-tools-2026)
- Agents: [LangGraph agentic RAG](https://docs.langchain.com/oss/python/langgraph/agentic-rag) · [Self-reflective RAG with LangGraph](https://www.langchain.com/blog/agentic-rag-with-langgraph) · [Agent frameworks compared 2026](https://agentmelt.com/blog/ai-agent-frameworks-compared-2026/) · [Agentic RAG survey](https://arxiv.org/pdf/2501.09136)
- Job queues: [Python task queues 2026](https://pyrastra.com/posts/python-task-queues-celery-dramatiq-taskiq-2026/) · [Procrastinate](https://pypi.org/pypi/procrastinate) · [Choosing a Python task queue in 2026](https://aleksul.space/posts/choosing-python-task-queue-library/)
- Serving: [text-embeddings-inference](https://github.com/huggingface/text-embeddings-inference)
