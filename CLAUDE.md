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
uv pip install -r requirements.txt -r requirements-evals.txt   # runtime + offline eval tooling
uvicorn app.main:app --reload --port 8000                       # dev server; also: python -m app.main
```

Frontend (`frontend/`, Vite + React 19, Tailwind 3):

```bash
cd frontend
npm install
npm run dev      # Vite dev server on :5173
npm run build    # tsc -b && vite build
npm run lint     # eslint
```

Docker (whole stack, from repo root): `docker compose up --build` → backend `:8000`, frontend (nginx) `:3000`.
The backend image bakes the embedding, reranker and tokenizer models in at build time (see `backend/Dockerfile`).

Ingestion & evaluation (from `backend/`; `.venv/bin/python` avoids `uv run` re-syncing the venv):

```bash
.venv/bin/python -m scripts.ingest_data            # ingest data/raw/*.pdf into Qdrant (skips unchanged files)
.venv/bin/python -m scripts.ingest_data --status   # registry: what is indexed, with chunk counts
.venv/bin/python -m scripts.ingest_data --force    # re-chunk + re-embed (parse still comes from cache)
.venv/bin/python -m scripts.inspect_query "..."    # every retrieval stage for one question, with scores
.venv/bin/python -m evals.retrieval_eval --label x [--show-misses]   # page-level hit@k / MRR / abstention, ~1 min
.venv/bin/python -m evals.answer_eval --limit 12   # LLM-judged groundedness/behaviour (needs OPENAI_API_KEY)
.venv/bin/python -m app.rag.safety                 # emergency-pattern self-check (asserts)
```

`evals/golden.jsonl` is the curated set (pages are 1-indexed PDF pages); `evals/results/` holds saved runs.

There is **no unit test suite** (no pytest). The eval scripts and the safety self-check are the only automated checks.

## Environment

`.env` at the **repo root** (gitignored). `backend/app/core/config.py` resolves it by absolute path, so the
backend finds it regardless of CWD; docker-compose reads the same file.

- `GROQ_API_KEY` — required for the backend to answer. `GROQ_API_KEY2` — optional second account; the LLM falls back
  to it on any primary error (e.g. 429).
- `QDRANT_URL` / `QDRANT_API_KEY` — Qdrant Cloud (free tier). The index is derived data: it can always be rebuilt from
  `data/raw` + `data/parsed`. A free cluster suspends after ~1 week idle.
- `LANGSMITH_API_KEY` / `LANGSMITH_TRACING` — tracing and the thumbs up/down feedback route. Without a key,
  `/api/feedback` returns 503 and the UI hides the rating buttons (via `/api/config`).
- `OPENAI_API_KEY` — offline only: `evals/answer_eval.py`, `evals/draft_golden.py`, the optional OpenAI embedder.
- `ALLOW_UPLOADS` (default `false`), `RATE_LIMIT_CHAT` (`20/minute` per IP), `MAX_QUESTION_CHARS` (2000),
  `CORS_ORIGINS` (localhost dev origins), `LOG_JSON` (`false`), `DATA_DIR` (defaults to `backend/data`).

## Architecture

Monorepo: FastAPI backend (`backend/`) + React SPA (`frontend/`), each with its own Dockerfile.

### Backend layering (`backend/app/`)

`api/routes/` → `services/rag_service.py` → `rag/` (pipeline stages) → `db/database.py` (SQLAlchemy) and
`rag/index.py` (Qdrant). `core/config.py` is Pydantic settings and **owns every filesystem path** (`raw_dir`,
`parsed_dir`, `figures_dir`, `uploads_dir`, `database_url`); never build paths with `os.path.dirname` chains.
`models/` = SQLAlchemy tables, `schemas/` = Pydantic request/response models.

Heavy objects are cached lazily (`functools.cache`): the Qdrant client, the embedder, the reranker and the Groq
model are built on first use, not at import. `/ready` checks Qdrant and the database, not the models.

Route handlers that do retrieval, LLM calls or ingestion are plain `def` (not `async def`) on purpose so
FastAPI runs them in its threadpool instead of blocking the event loop.

### RAG pipeline (`backend/app/rag/`)

`retrieve.py` — query side, plain functions over a `Retrieved` dataclass:
1. `search_query()`: a follow-up is searched as "previous user question + question" (no rewrite model; measured
   better and faster, see the roadmap log).
2. `index.search()`: Qdrant runs dense (MedEmbed-small, 384-d) + BM25 as prefetches and fuses them with RRF,
   returning `CANDIDATE_POOL` (30) candidates.
3. CrossEncoder `ms-marco-MiniLM-L-6-v2` reranks; `select()` keeps at most `TOP_K` (5) above `MIN_SCORE` (-1.0),
   at most 2 chunks per page and 1 figure. Nothing above the gate → `is_relevant` is False.

`generate.py` — sources go in the **user** turn as numbered `[n]` blocks (never the system prompt, so an uploaded
document can't pose as an instruction); a `MAX_PROMPT_TOKENS` (3500) budget drops low-ranked sources first, then
old history; citations come from the `[n]` markers the model wrote; the disclaimer is appended in code.
Nothing relevant → fixed refusal (or a clarifying question for vague questions), no LLM call.

`safety.py` — emergency / self-harm regexes checked **before** retrieval; fixed replies. `images.py` — uploads are
content-sniffed, re-encoded (EXIF stripped), stored by hash. `llm.py` — Groq `qwen/qwen3.8-27b` (vision),
`reasoning_effort="none"`, `max_tokens=700`, `timeout=60`, `with_fallbacks` to the second key.

Measured on the golden set (2026-09-18, n=71 graded): rerank hit@3 87%, hit@5 93%, hit@10 99%; abstention 94% of
answerable answered, 90% of off-topic/not-in-corpus refused. Groq budget: 8,000 tokens/min per key (input +
output), 1,000 output tokens/min; each image costs a fixed 1,794 input tokens.

### API surface

- `POST /api/chat/stream` (SSE, rate limited, 413 over `MAX_QUESTION_CHARS`, 400 on a rejected image): emits
  `data: {"content": "..."}` per token, then exactly one `data: {"citations": [...], "run_id": "..."}`. A failure
  after the stream opened arrives as `data: {"error": "..."}` and the turn is not persisted. The route stores the
  user message before generation and the assistant message (citations as JSON) after. There is deliberately no
  non-streaming sibling any more.
- `POST /api/feedback` — thumbs up/down onto the LangSmith run. `GET /api/config` — `uploads_enabled`,
  `feedback_enabled` for the UI. `GET /api/documents` — indexed books from the registry.
- `GET/POST/DELETE /api/sessions…` — global, no auth (Roadmap 5.2 is out of scope for now).
- Static mounts: `/documents` (source PDFs, for `#page=N` deep links), `/figures`, `/uploads`.

### Frontend (`frontend/src/`)

Feature-based layout. `App.tsx` renders `features/chat/components/chat-page.tsx`, which composes
`chat-header`, `session-sidebar` (sessions grouped by day + the indexed books), `message-list` (empty state with
example questions, thinking indicator, → `message-bubble`) and `chat-composer`.

- `features/chat/hooks/use-chat.ts` — all session/message/streaming state; `status` is `idle | thinking |
  streaming`; `stop()` aborts the fetch; `retry()` resends a failed turn.
- `features/chat/api.ts` — REST calls, `streamChat` (async generator over the SSE body, takes an `AbortSignal`),
  `ApiError` + `describeError()` which turns 429/413/400/network failures into one user-facing sentence.
- Design tokens live in `src/index.css` as RGB triples (`--bg`, `--surface`, `--ink`, `--accent`, …) and are
  exposed through `tailwind.config.js` (`bg-surface`, `text-ink-2`, `bg-accent/10`); dark mode is the `dark` class,
  set before first paint by the inline script in `index.html`. One accent colour, IBM Plex Sans + Mono.
- `components/ui/` — shared primitives only (`button.tsx`); feature UI does not go here.
- Import alias `@/` → `src/`.

### Ingestion (`backend/app/rag/ingest.py` → `index.py` → Qdrant Cloud)

- Docling parse cached at `data/parsed/<file-sha256>-p<PARSE_VERSION>.json` (parsing is the expensive step) →
  `HybridChunker` (400 tokens, heading-contextualized, noise sections dropped) + figure chunks (caption text, image
  stored by hash under `data/figures/`) → diff against the IDs already in Qdrant → embed only new chunks, delete
  vanished ones **after** upserting.
- Collection `medibot_chunks_<EMBED_TAG>` behind alias `medibot_chunks`; named vectors `dense` + `bm25` (sparse,
  IDF modifier, computed server-side by Qdrant). `promote()` moves the alias atomically.
- `app/models/document.py`: registry (`content_sha256` + `PIPELINE_VERSION` decide whether anything runs).
- Bump `ingest.PIPELINE_VERSION` when chunking or filtering changes; change `EMBED_TAG` for a new embedding model.
- `POST /api/upload` runs the same `ingest_file()` and is gated by `ALLOW_UPLOADS` (default off). Docling is
  imported inside that handler so the API doesn't pay for it unless uploads are on.

### Persistence (`backend/data/`, gitignored, one Docker volume)

`medibot.db` (SQLite; tables via `create_all`, added columns via `ensure_columns()` as a stand-in for migrations),
`raw/` (source PDFs), `parsed/` (Docling cache, ~280 MB), `figures/`, `uploads/` (user images).

## Gotchas

- `frontend/.env` points `VITE_API_BASE_URL` at `:8001`, but the backend and everything else use `:8000`. For
  local dev, fix or delete `frontend/.env` (code default is already `:8000`).
- Knowledge base coverage: `Medical_book.pdf` is Gale Encyclopedia of Medicine 2nd ed. **Volume 1 only (entries
  A–B)**; `AnatomyandPhysiology-OP.pdf` is OpenStax A&P. Disease questions outside A–B only hit the anatomy book.
- `requirements.txt` is pinned to the tested versions and installs CPU-only torch via the PyTorch index; the
  `.venv` may hold newer transitive packages than a fresh install. `uv sync` re-resolves from `pyproject.toml`.
- The rate limiter keys on the raw client IP: behind a proxy that isn't on localhost, every user shares one bucket
  until uvicorn is told to trust `X-Forwarded-For` (`--forwarded-allow-ips`).
- Session timestamps are stored as naive UTC; the frontend appends `Z` before parsing them.
