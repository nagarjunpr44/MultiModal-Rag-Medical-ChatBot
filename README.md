# Medibot

A retrieval-augmented medical assistant that answers questions **only from indexed reference textbooks**, cites the
page every claim came from, and refuses what the books don't cover. FastAPI + React, Qdrant Cloud, Groq.

It is a portfolio project built to learn and demonstrate production RAG practice: measured retrieval, safety
behaviour you can audit, structured logs, rate limits, tracing and a feedback loop. It is **not** a medical device.

## What it does

- **Hybrid retrieval**: dense (MedEmbed) + BM25 fused with RRF inside Qdrant, then a cross-encoder rerank and a
  calibrated relevance gate. Correct page in the top 5 for 93% of the golden set, 99% in the top 10.
- **Grounded answers with citations**: the model cites `[n]` markers that map back to page-level sources, shown as
  chips that deep-link into the PDF. Figures are indexed by caption and shown as thumbnails when cited.
- **Safety first**: emergency and self-harm patterns get a fixed reply before retrieval runs; vague questions get a
  clarifying question; off-topic questions get a refusal, never a guess; every answer carries a disclaimer.
- **Multimodal**: attach an image (an X-ray, a report) and the vision model reads it alongside the sources.
- **Conversation memory**: follow-ups reuse the previous question for retrieval, no rewrite model needed.
- **Incremental ingestion**: Docling parse cached by file hash, structure-aware chunking, only changed chunks are
  re-embedded, blue/green index swap when the embedding model changes.
- **Operations**: JSON logs with a request id per turn, per-IP rate limits, `/health` and `/ready`, input caps,
  LangSmith tracing with thumbs up/down feedback attached to the exact trace.
- **Evaluation**: a curated golden set (89 questions), a retrieval eval that runs in about a minute with no LLM, and
  an LLM-judged answer eval. Every retrieval change is compared against the last recorded baseline.

## Architecture

```text
Browser (React SPA)  ──►  FastAPI  ──►  retrieve: hybrid search (Qdrant Cloud) → rerank → gate → select
                           │            generate: numbered sources → Groq (qwen, vision) → citations from [n]
                           │
                           ├── SQLite: sessions, messages, document registry
                           └── LangSmith: traces, datasets, feedback
```

```text
backend/
  app/api/routes/     chat.py (SSE stream + feedback), sessions.py, documents.py, upload.py
  app/rag/            retrieve.py, generate.py, safety.py, images.py, index.py (Qdrant), ingest.py (Docling), llm.py
  app/core/           config.py (settings + every path), logging.py, limits.py
  evals/              golden.jsonl, retrieval_eval.py, answer_eval.py, langsmith_eval.py, results/
  scripts/            ingest_data.py, inspect_query.py
frontend/src/
  features/chat/      api.ts, hooks/use-chat.ts, components/ (page, header, sidebar, message list, composer)
docs/RAG_ROADMAP.md   the phase-by-phase log, with numbers, of how the pipeline got here
```

## Running it

Create `.env` at the repo root:

```bash
GROQ_API_KEY=...        # required
GROQ_API_KEY2=...       # optional second account, used as a fallback on rate limits
QDRANT_URL=...          # Qdrant Cloud cluster (free tier is enough)
QDRANT_API_KEY=...
LANGSMITH_API_KEY=...   # optional: tracing + feedback
LANGSMITH_TRACING=true
```

**Docker** (backend on `:8000`, frontend on `:3000`):

```bash
docker compose up --build
```

**Local development:**

```bash
cd backend
uv venv && source .venv/bin/activate
uv pip install -r requirements.txt            # add -r requirements-evals.txt for the eval tooling
uvicorn app.main:app --reload --port 8000

cd ../frontend
npm install && npm run dev                     # http://localhost:5173
```

**Index the books** (PDFs in `backend/data/raw/`; unchanged files are skipped on re-runs):

```bash
cd backend
.venv/bin/python -m scripts.ingest_data
.venv/bin/python -m scripts.ingest_data --status
```

## Evaluation

```bash
cd backend
.venv/bin/python -m evals.retrieval_eval --label my-change      # hit@k, MRR, abstention; ~1 min, no LLM
.venv/bin/python -m evals.answer_eval --limit 12                 # LLM-judged groundedness (needs OPENAI_API_KEY)
.venv/bin/python -m scripts.inspect_query "what causes a bedsore?"   # why did it say that?
.venv/bin/python -m app.rag.safety                               # emergency pattern self-check
```

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `ALLOW_UPLOADS` | `false` | Enables `POST /api/upload`; keep off until there is an admin role |
| `RATE_LIMIT_CHAT` | `20/minute` | Per-IP limit on `/api/chat/stream` |
| `MAX_QUESTION_CHARS` | `2000` | Longer questions get a 413 |
| `CORS_ORIGINS` | localhost dev origins | Comma-separated allowed origins |
| `LOG_JSON` | `false` | One JSON line per event, for log search |
| `EMBED_MODEL` / `EMBED_TAG` | MedEmbed-small | Changing the tag builds a new collection behind the alias |

## What is deliberately not built yet

Documented in `docs/RAG_ROADMAP.md` (Phase 5) with the trigger for each: authentication and per-user sessions,
Postgres, background ingestion, Redis caching, a load test. Until auth exists, sessions are global and the app
should not be exposed publicly.

## Disclaimer

Medibot is an educational project. It is not a medical device and must not be used for diagnosis or to replace
professional medical advice.

## License

MIT, see [LICENSE](LICENSE).
