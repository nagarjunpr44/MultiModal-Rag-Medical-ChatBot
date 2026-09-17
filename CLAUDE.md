# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Working agreements

- **Roadmap = `docs/RAG_ROADMAP.md`, a checklist.** Read its **Progress** section before starting work. When an item
  is done, tick it (`- [x]`), update "Current phase / Next step", and add a dated line to its Log (with eval numbers
  if retrieval changed). This is how context carries across chat sessions.
- **Comments:** write short, meaningful comments frequently: the *why* of each non-obvious step, not a restatement of
  the code. The owner is learning RAG through this codebase.
- Retrieval changes are judged with `backend/evals/retrieval_eval.py` against the last baseline recorded in the Log.

## Commands

Backend (`backend/`, Python 3.11, deps in `backend/.venv`):

```bash
cd backend
uv pip install -r requirements.txt          # or: uv sync  (pyproject.toml + uv.lock)
uvicorn app.main:app --reload --port 8000   # dev server; also: python -m app.main
```

Frontend (`frontend/`, Vite + React 19):

```bash
cd frontend
npm install
npm run dev      # Vite dev server on :5173
npm run build    # tsc -b && vite build
npm run lint     # eslint
```

Docker (whole stack, from repo root): `docker compose up --build` → backend `:8000`, frontend (nginx) `:3000`.

Ingestion & evaluation (from `backend/`):

```bash
.venv/bin/python -m scripts.ingest_data            # ingest data/raw/*.pdf into Qdrant (skips unchanged files)
.venv/bin/python -m scripts.ingest_data --status   # registry: what is indexed, with chunk counts
.venv/bin/python -m scripts.ingest_data --force    # re-chunk + re-embed (parse still comes from cache)
uv run scripts/generate_test_set.py # Ragas synthetic testset -> data/rag_testset.csv  (needs OPENAI_API_KEY)
uv run scripts/evaluate_rag.py      # Ragas scores -> data/evaluation_report.csv        (needs OPENAI_API_KEY)
```

Retrieval eval (Roadmap Phase 0, from `backend/`; `.venv/bin/python` avoids `uv run` re-syncing the venv):

```bash
.venv/bin/python -m evals.retrieval_eval --label baseline   # page-level hit@k / MRR / abstention, no LLM, ~40 s
.venv/bin/python -m evals.retrieval_eval --label x --show-misses  # print top-3 chunks for misses (label pooling)
.venv/bin/python -m evals.draft_golden --per-doc 30          # LLM-drafted questions -> evals/golden_draft.jsonl for review
```

`evals/golden.jsonl` is the curated set (pages are 1-indexed PDF pages); `evals/results/` holds saved runs.

There is **no unit test suite** (no pytest, no `test_*.py`). The eval scripts are the only automated checks.

## Environment

`.env` at the **repo root** (gitignored). `backend/app/core/config.py` resolves it by absolute path, so the
backend finds it regardless of CWD; docker-compose reads the same file.

- `GROQ_API_KEY` — required for the backend to start (the RAG singleton is built at import time).
- `GROQ_API_KEY2` — optional second Groq account; the LLM falls back to it on any primary error (e.g. 429).
- `OPENAI_API_KEY` — only used offline: Ragas `scripts/` and `evals/draft_golden.py`.
- `QDRANT_URL` / `QDRANT_API_KEY` — Qdrant Cloud (free tier). The index is derived data: it can always be
  rebuilt from `data/raw` + `data/parsed`. Note a free cluster suspends after ~1 week idle.
- `ALLOW_UPLOADS` — optional, default `false`. `POST /api/upload` returns 403 unless enabled.
- `DATA_DIR` — optional; defaults to `backend/data` (`/app/data` in Docker).

## Architecture

Monorepo: FastAPI backend (`backend/`) + React SPA (`frontend/`), each with its own Dockerfile.

### Backend layering (`backend/app/`)

`api/routes/` → `services/` → `db/` (SQLAlchemy `database.py`, Chroma `vectordb.py`).
`core/config.py` is Pydantic settings and **owns every filesystem path** (`raw_dir`, `images_dir`,
`corpus_path`, `chroma_dir`, `database_url`) — never build paths with `os.path.dirname` chains.
`models/` = SQLAlchemy tables, `schemas/` = Pydantic request/response models.

**Everything is a module-level singleton**: `settings`, `vector_db`, `rag_service`, `document_processor`.
Importing `app.services.rag_service` (which `scripts/evaluate_rag.py` and the API both do) eagerly
constructs `RAGService()` — this downloads/loads the CrossEncoder model, connects to ChromaDB,
initializes OpenCLIP, rebuilds the BM25 index from `data/corpus.json`, and needs `GROQ_API_KEY`.
Any import of that module pays the full cost.

Route handlers that do retrieval, LLM calls or ingestion are plain `def` (not `async def`) on purpose so
FastAPI runs them in its threadpool instead of blocking the event loop.

### RAG pipeline (`backend/app/services/rag_service.py`)

Two-stage retrieval in `_retrieve_and_rerank`:

1. **Hybrid search**: `app.rag.index.search()` — Qdrant runs dense + BM25 as prefetches and fuses them
   with RRF in one call, returning `CANDIDATE_POOL` (30) candidates.
2. **Re-rank**: CrossEncoder `ms-marco-MiniLM-L-6-v2` scores `[question, chunk]` pairs, keeps top
   `n_results` (default 3).

Citations come only from re-ranked chunks whose CrossEncoder score is **> 0** (the empirical
relevant/irrelevant boundary — off-topic questions get zero citations even though chunks are still
retrieved). Pages come from the payload's `page_start`, already 1-indexed.

Measured on the golden set (2026-09-17): correct page in the top 3 for **83%** of questions (was 76% on
the old Chroma/CLIP path); in the candidate pool for **96%** (was 80%). Retrieved **figures are disabled**
until Phase 3 rebuilds them from Docling; user-attached images still work.

`_build_messages` is the single place prompts are assembled (system prompt + history + multimodal
question). `get_answer` (blocking) and `stream_answer` (returns `(token_iterator, citations)`) both use it.
The service is DB-free — chat history loading and persistence live in `api/routes/chat.py`.

The LLM is Groq `qwen/qwen3.8-27b` (vision; 3.6 was retired) with `reasoning_effort="none"` (qwen emits
chain-of-thought by default without it), `max_tokens=1024`, `timeout=60`, wrapped in `with_fallbacks` to the
`GROQ_API_KEY2` account. Retrieved images + any per-turn user-attached image
are base64'd into a multimodal `HumanMessage`. The system prompt (`_build_system_prompt`) enforces a
medical-only guardrail (refuse non-medical or out-of-context questions, no outside knowledge) and a
mandatory `---`-fenced disclaimer footer.

### Streaming contract

`POST /api/chat/stream` (SSE): emits `data: {"content": "..."}` per token, then exactly **one** final
`data: {"citations": [...]}` event after the text completes. The route persists the user message before
generation and the assistant message (citations as a JSON string) after the stream finishes.
`POST /api/chat` is the non-streaming sibling, returns `{response, citations}`, no history, no persistence.

### Frontend (`frontend/src/`)

Feature-based layout. `App.tsx` renders `features/chat/components/chat-page.tsx`, which composes
`chat-header`, `session-sidebar`, `message-list` (→ `message-bubble`) and `chat-composer`.

- `features/chat/hooks/use-chat.ts` — all session/message/streaming state.
- `features/chat/api.ts` — REST calls + `streamChat`, an async generator that parses the SSE line buffer.
- `lib/api-client.ts` — `API_BASE_URL`, `DOCS_BASE_URL`, shared axios instance.
- `components/ui/` — shared shadcn-style primitives only; feature UI does not go here.
- Import alias `@/` → `src/` (configured in `vite.config.ts` + `tsconfig.app.json`).

### Ingestion v2 (`backend/app/rag/`, Roadmap Phase 1) — the path new work should use

`scripts/ingest_data.py` → `app/rag/ingest.py` → `app/rag/index.py` → Qdrant Cloud.

- `ingest.py`: Docling parse cached at `data/parsed/<file-sha256>.json` (parsing is the expensive step, so it
  happens once per file version) → `HybridChunker` (400 tokens, heading-contextualized, noise sections dropped)
  → diff against the IDs already in Qdrant → embed only new chunks, delete vanished ones **after** upserting.
- `index.py`: collection `medibot_chunks_bge-small-v1` behind alias `medibot_chunks`, named vectors `dense`
  (bge-small-en-v1.5, 384-d cosine) + `bm25` (sparse, IDF modifier, computed server-side by Qdrant).
  `search()` runs both as prefetches and fuses them with RRF in one call.
- `app/models/document.py`: registry (`content_sha256` + `PIPELINE_VERSION` decide whether anything runs).
- Bump `ingest.PIPELINE_VERSION` when chunking or filtering changes; change `index.EMBED_TAG` for a new
  embedding model, which builds a new collection and swaps the alias.

`POST /api/upload` runs the same `ingest_file()` and is gated by `ALLOW_UPLOADS` (default off).

**Dead code, kept only until the current work is committed** (Roadmap 1.10): `app/services/document_processor.py`,
`app/db/vectordb.py`, `data/chroma/`, `data/corpus.json`, `scripts/generate_test_set.py`, and `BaselineSystem`
in `evals/retrieval_eval.py` (still useful for `--system baseline` comparisons). Nothing in the API imports them.

### Legacy ingestion (`backend/app/services/document_processor.py`, no longer used)

PDF → Docling (layout-aware parse) → `HybridChunker` (400 reranker tokens, heading-contextualized) → text chunks
added to Chroma **and** `data/corpus.json` (as `{text, metadata}`), plus Docling-cropped figures → `data/images/` →
URIs added to Chroma. Triggered by `POST /api/upload` or `scripts/ingest_data.py`.

**The live data predates this code:** Chroma rows and `corpus.json` (bare strings, no metadata) come from the old
PyMuPDF ingest with *absolute-path* `source` metadata. Don't re-ingest into it (see Roadmap immediate fix 3);
Phase 1 rebuilds the index in Qdrant.

### Persistence (`backend/data/`, gitignored, one Docker volume)

- `medibot.db` — SQLite, tables auto-created on startup via `Base.metadata.create_all`.
- `chroma/` — persistent Chroma. Only `multimodal_knowledge_base` is live; the other three
  collections are leftovers from earlier iterations.
- `corpus.json` — append-only text-chunk list; the BM25 index is rebuilt from it on every startup.
- `raw/` — uploaded source PDFs, also mounted at `/documents/*` so citation links can deep-link
  to `<pdf>#page=N`. `images/` — extracted figures.

## Gotchas

- `frontend/.env` points `VITE_API_BASE_URL` at `:8001`, but the backend and everything else use
  `:8000`. For local dev, fix or delete `frontend/.env` (code default is already `:8000`).
- Groq limits (per key, measured 2026-09-17 from API `usage`): 8,000 tokens/min counting input **and** output; the
  limiter also counts part of the requested `max_tokens` up front. Each image = **1,794 input tokens, fixed**
  (same for 988×638 and 256×165). Normal text questions attach **no** retrieved images (0 of 75 eval questions:
  OpenCLIP never ranks images into the dense top 15), so image cost only matters for user-uploaded images.
- Knowledge base coverage: `Medical_book.pdf` is Gale Encyclopedia of Medicine 2nd ed. **Volume 1 only (entries
  A–B)**; `AnatomyandPhysiology-OP.pdf` is OpenStax A&P. Disease questions outside A–B only hit the anatomy book.
- `backend/.venv` has drifted from `uv.lock` (installed via `uv pip install -r requirements.txt`);
  `uv run`/`uv sync` will re-sync it to the lock and may downgrade packages.
- Keep `requirements.txt` (used by `backend/Dockerfile`) and `pyproject.toml`/`uv.lock` in sync.
- CORS is `allow_origins=["*"]`; there is no Vite proxy — the SPA calls the API host directly.
