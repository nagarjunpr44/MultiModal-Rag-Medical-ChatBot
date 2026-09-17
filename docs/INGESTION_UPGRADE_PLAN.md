# Data Ingestion Layer — Production Upgrade Plan

**Status:** proposal · **Scope:** ingestion layer (stages 1–5 of the RAG pipeline) plus the operational scaffolding it depends on · **Target:** enterprise-grade, multi-thousand-user deployment

---

## 1. Why the current ingestion layer doesn't scale

`backend/app/services/document_processor.py` *is* the ingestion layer: a single `process_pdf()` method with `PyMuPDFLoader` and `fitz` calls inline, called synchronously from an `async def` FastAPI handler.

Concrete failure modes:

| Problem | Consequence at scale |
|---|---|
| `process_pdf` runs inside the request handler, and it's blocking CPU/IO work in an `async` route | One 135 MB PDF freezes the **entire event loop** — every chat request included — for minutes |
| Only `filename.endswith(".pdf")` validation | No size cap, no MIME sniff, no page limit, no encrypted-PDF rejection; a malformed or huge file takes the worker down |
| `backend/data/corpus.json` is read-modify-write of a growing JSON list | Lost updates under concurrent upload; O(n) rewrite every ingest; BM25 index rebuilt from scratch on every boot; BM25 hits carry **no metadata** so they can never be cited |
| No content hash, no document registry | Re-uploading a file silently duplicates every chunk in the BM25 corpus; no way to list, delete, re-index, or audit a document |
| No transactionality | A failure after the text `collection.add` but before images leaves partial state with no cleanup |
| Positional chunk IDs (`<basename>_text_<i>`) | Can't update or delete one document's chunks cleanly |
| `print()` statements, no metrics, no traces | No way to know ingestion health, throughput, or why a document failed |
| PDF-only, and only *embedded raster* images | No DOCX / HTML / scanned-PDF / DICOM / standalone-image path; scanned pages ingest as **zero text**, silently |
| `OpenCLIPEmbeddingFunction` for text and images in one space | OpenCLIP text embeddings are weak for prose retrieval vs. modern text embedders |
| Local `chromadb.PersistentClient`, single writer | Concurrent ingest + query contend on a file lock |

## 2. Reference model

Production RAG is a nine-stage pipeline with a feedback loop into evaluation ([bigdataboutique](https://bigdataboutique.com/blog/rag-pipeline-end-to-end-architecture-guide), [Unstructured](https://unstructured.io/insights/rag-pipeline-best-practices-enterprise)):

```
Ingestion → Parsing → Chunking → Embedding → Indexing → Hybrid Retrieval → Reranking → Generation → Eval/Observability
└──────────────────── "the ingestion layer" (this document) ────────────────────┘
```

Guiding principles from the research:

- **"Chunking quality is bounded by parse quality. Garbage in, garbage out."** ([bigdataboutique](https://bigdataboutique.com/blog/rag-pipeline-end-to-end-architecture-guide))
- **ACLs / tenancy are a stage-1 problem, not a stage-5 problem** — retrofitting access control is "prohibitive" and leak-prone. Reserve the fields now even if unused.
- **Stages exist for replaceability** — each stage swappable without retesting the whole.
- **Push over pull** — webhooks / change-data-capture beat scheduled crawls for incremental updates with delete handling.
- **Design for at-least-once delivery** — idempotency keyed on a content hash, unique constraint on `(doc_id, chunk_index)` for safe retries ([LangChain indexing](https://reference.langchain.com/python/langchain-core/indexing), [apxml](https://apxml.com/courses/langchain-production-llm/chapter-4-production-data-retrieval/data-update-synchronization)).

## 3. Target architecture

```
┌─────────────┐   SOURCE CONNECTORS (pluggable)
│  upload     │   yield (bytes | stream, SourceMeta{origin_uri, acl_groups,
│  URL fetch  │                                        tenant_id, contains_phi, fetched_at})
│  S3 / GCS   │
│  (SharePoint│
│   / Drive)  │
└──────┬──────┘
       │  POST /api/v1/documents  →  202 Accepted + job_id
       ▼
┌───────────────────────────────────────────────────────────────────────┐
│  INGESTION WORKER  (arq + Redis → Temporal when SLAs demand)           │
│  durable, resumable, per-stage retry + exponential backoff + DLQ       │
│                                                                        │
│  1. VALIDATE     size cap · MIME magic-byte sniff · page cap ·         │
│                  reject encrypted/corrupt · SHA-256 → idempotency check│
│  2. PARSE        registry: MIME → parser plugin                        │
│                    · Docling         → PDF (layout, 97.9% tables)      │
│                    · PyMuPDF/fitz    → PDF raster images (filtered)    │
│                    · Unstructured    → DOCX/PPTX/XLSX/HTML/MD/EML/img  │
│                    · pydicom         → DICOM (.dcm)                    │
│                    · faster-whisper  → audio  (later)                  │
│                  → ParsedDocument{ blocks[], assets[], doc_metadata }  │
│  3. NORMALIZE    clean · language detect · exact + near-dup (MinHash) ·│
│                  [PHI de-id via Presidio]  (gated by contains_phi)     │
│  4. CHUNK        layout-aware (section/heading/table boundaries),      │
│                  256–512 tokens, 10–20% overlap                        │
│                  + Contextual Retrieval: prepend 50–100-tok context    │
│                    generated by a cheap LLM w/ prompt caching          │
│  5. EMBED        text  → bge-large-en-v1.5 / e5 / Voyage (batched)     │
│                  image → CLIP/SigLIP  OR  VLM caption-and-index        │
│  6. INDEX        upsert by doc_id (delete-then-insert all chunks);     │
│                  dense + sparse; blue-green via index_version          │
└───────────────┬──────────────────────────────┬────────────────────────┘
                ▼                              ▼
     ┌────────────────────┐        ┌──────────────────────────┐
     │  Postgres          │        │  Object store (S3/MinIO) │
     │  · pgvector (dense) │        │  · raw source files      │
     │  · FTS / BM25 (sparse)│      │  · extracted assets      │
     │  · documents registry│      └──────────────────────────┘
     │  · chunks / assets   │
     │  · chat sessions (from SQLite)
     │  · RecordManager (hashes)
     └────────────────────┘
                │
                ▼   Hybrid retrieval: dense ∥ sparse → RRF(k=60) → rerank top-100→5
        (retrieval/generation layer — mostly unchanged; see §7)
```

### Data model (Postgres)

```
documents
  id              text  PK        -- SHA-256 of raw bytes
  source_type     text            -- upload | url | s3 | ...
  origin_uri      text
  filename        text
  mime            text
  title           text
  page_count      int
  byte_size       bigint
  lang            text
  parser          text
  parser_version  text
  status          text            -- pending|parsing|chunking|embedding|indexing|complete|failed
  error           text
  chunk_count     int
  asset_count     int
  contains_phi    bool  default false
  acl_groups      text[]          -- reserved for multi-tenant; empty = public
  tenant_id       text            -- reserved
  index_version   int             -- for blue-green reindex
  ingested_at     timestamptz
  updated_at      timestamptz

chunks
  id                  text PK      -- f"{doc_id}:{chunk_index}"  (deterministic)
  doc_id              text FK
  chunk_index         int
  original_text       text         -- shown in citations / UI
  contextualized_text text         -- what gets embedded + FTS-indexed
  page                int
  section_path        text         -- "Chapter 3 > Cardiac Cycle"
  char_start          int
  token_count         int
  embedding           vector(1024)
  fts                 tsvector      -- generated column
  UNIQUE (doc_id, chunk_index)

assets
  id        text PK               -- SHA-256 of image bytes
  doc_id    text FK
  kind      text                  -- figure | photo | chart | dicom_frame
  page      int
  uri       text                  -- object-store key
  caption   text                  -- VLM-generated, indexed with chunks
  width     int
  height    int
```

## 4. Key design decisions

### D1 — Ingestion is an async, resumable job, not a request handler
`POST /api/v1/documents` streams the upload to the object store, writes a `documents` row (`status=pending`), enqueues a job, returns **202 + `job_id`**. `GET /api/v1/documents/{id}` returns live status/progress/error.

**Queue:** start with **arq (Redis)** — async-native, matches FastAPI, minimal ops. Migrate to **Temporal** when ingestion needs multi-hour durable orchestration: Temporal *retries only the failed activity; completed steps stay completed*, whereas Celery/arq retry the whole task ([temporal.io](https://temporal.io/blog/how-rapidflare-built-a-million-document-ingestion-pipeline-for-agents-on-temporal), [codenicelystudio](https://codenicelystudio.com/blog/businesses/saas/celery-vs-temporal-vs-bullmq-job-queue-comparison)). Don't stand up a Temporal cluster for the current volume — but write stage functions as pure, checkpointed units so the migration is mechanical.

**Failure handling:** exponential backoff on transient errors, a **dead-letter queue** for documents that fail repeatedly so the rest of a batch proceeds ([extend.ai](https://www.extend.ai/resources/batch-document-ingestion-rag-knowledge-bases)).

### D2 — Source connectors, separate from parsers
A `Source` yields `(bytes|stream, SourceMeta)`. `upload` and `url` first; `s3`/`gcs` bucket sync next; SharePoint/Drive later. **Capture ACL / tenant / `contains_phi` at this boundary** as first-class metadata.

### D3 — Parser registry + canonical `ParsedDocument`
MIME/extension → parser callable. Every parser returns the same `ParsedDocument { blocks[], assets[], doc_metadata }`, so stages 3–6 never branch on format.

| Format | Parser | Why |
|---|---|---|
| PDF (text, tables, layout) | **Docling** | MIT, runs **offline/local** (fits this app's self-hosted model), 97.9% complex-table accuracy, emits section hierarchy ([reducto comparison](https://llms.reducto.ai/document-parser-comparison), [mixpeek](https://mixpeek.com/curated-lists/best-document-parsing-tools)) |
| PDF embedded images | **PyMuPDF / fitz** (keep) | Better raw-image extraction than Unstructured; **add** min-dimension/size filter + dedup-by-hash to drop logos/icons |
| DOCX, PPTX, XLSX, HTML, MD, EML, image OCR | **Unstructured** (already a dependency, currently unused) | Broadest format coverage (30+), element types (Title/NarrativeText/Table/Image), OCR built in ([Unstructured](https://unstructured.io/insights/rag-systems-best-practices-unstructured-data-pipeline)) |
| DICOM (`.dcm`) | **pydicom** | The real medical-imaging format; pixel array → asset, tags → metadata |
| Audio (later) | **faster-whisper** | Dictation / lecture notes |

Alternative to Docling if a managed dependency + per-doc cost is acceptable: **LlamaParse** (~6 s/doc, strong tables, layout-aware) ([llamaindex](https://www.llamaindex.ai/insights/best-llm-document-parser-2025)).

**Tables → markdown**, never flattened prose. **Scanned/image-only pages** (images present, ~0 extractable text) → OCR path, or at minimum surface a warning in the job result instead of silently ingesting nothing.

### D4 — Normalization + optional PHI de-identification
Between parse and chunk: whitespace/boilerplate cleanup, language detection, exact + near-duplicate removal (MinHash/SimHash).

This is a **medical** app. If clinical notes / patient documents are ever in scope, add a **PHI de-identification** stage gated by a per-source `contains_phi` flag. The standard pattern is *de-identify → embed → re-identify for authorized clinicians, with an audit trail* ([towardsai](https://pub.towardsai.net/the-builders-notes-building-a-hipaa-compliant-rag-system-for-clinical-notes-b69d92448607), [aptible](https://www.aptible.com/hipaa-ai-security/phi-deidentification)). Tooling: **Microsoft Presidio** (Analyzer + Anonymizer, plus an Image Redactor for scanned docs) ([github.com/microsoft/presidio](https://github.com/microsoft/presidio)). Caveat from the docs: automated detection "will [not] find all sensitive information" — pair it with access control, encryption at rest, and BAA-covered infrastructure.

*The textbooks currently ingested (AnatomyandPhysiology, Medical_book) contain no PHI — this stage is dormant until a PHI-bearing source is added.*

### D5 — Structure-aware chunking + Contextual Retrieval
- **Baseline:** 256–512 tokens, 10–20% overlap ([bigdataboutique](https://bigdataboutique.com/blog/rag-pipeline-end-to-end-architecture-guide)). Current code (1000 chars / 200 overlap) is char-based and structure-blind.
- **Layout-aware boundaries:** split on the parser's headings / list / table boundaries, not blind windows.
- **Contextual Retrieval** ([Anthropic](https://www.anthropic.com/engineering/contextual-retrieval)): prepend a 50–100-token, chunk-specific context blurb generated by a cheap model with the whole document in the prompt and **prompt caching** on. Measured retrieval-failure reduction:

  | Technique | Top-20 failure rate |
  |---|---|
  | Baseline | 5.7% |
  | + Contextual embeddings | 3.7% (−35%) |
  | + Contextual BM25 | 2.9% (−49%) |
  | + Reranking | 1.9% (−67%) |

  One-time cost ≈ **$1.02 per million document tokens** with caching. This is the single highest-ROI retrieval change and it happens **at ingestion time**. Store `contextualized_text` (embed + FTS) separately from `original_text` (display + citation).

### D6 — Split text and image embeddings
Stop using one OpenCLIP space for both.

- **Text:** a real text embedder — self-hostable `BAAI/bge-large-en-v1.5` or `intfloat/e5-large-v2` (top MTEB, open), or hosted **Voyage** / **Cohere Embed 4** / OpenAI `text-embedding-3-large`. Anthropic found Voyage and Gemini "particularly effective" for contextual retrieval.
- **Images:** keep a CLIP-family model (OpenCLIP / SigLIP) for pixel retrieval, **or** move to **caption-and-index** — a VLM (you already run one on Groq) writes a rich caption that goes into the *text* index ([bigdataboutique multimodal](https://bigdataboutique.com/blog/multimodal-rag-retrieval-over-images-pdfs-and-text)). For a diagram-heavy textbook, caption-and-index keeps a single text index and is the pragmatic pick; **ColPali / ColQwen** page-as-image retrieval is the frontier option if figure retrieval becomes central ([medium/intuitivedl](https://medium.com/@intuitivedl/rag-with-colpali-everything-you-need-to-know-46b7bd50901b)).
- **Batch** embedding calls at ingestion (a top cost lever).

Trade-off: lose direct text→image vector matching; gain much stronger prose retrieval. The app's answers are text-grounded with images as support, so this is the right call.

### D7 — Consolidate storage; idempotent indexing
**Drop `corpus.json`.** Replace three stores (Chroma + SQLite + `corpus.json`) with **one Postgres instance**: `pgvector` for dense, Postgres FTS (or [ParadeDB `pg_search`](https://www.paradedb.com/) for real BM25) for sparse, SQL for the registry and chat history. pgvector is production-grade to ~50–100 M vectors and has the most expressive metadata filtering when SQL fits ([medium/pratik-rupareliya](https://medium.com/@pratik-rupareliya/top-15-vector-databases-in-2026-a-production-decision-guide-from-100-enterprise-deployments-dd58a04f51a5), [firecrawl](https://www.firecrawl.dev/blog/best-vector-databases)).

**Idempotency:** a `RecordManager`-style table tracks a content hash per chunk. Re-ingest = delete every chunk for `doc_id`, re-chunk, re-embed, insert (LangChain `incremental`/`full` deletion modes). Unique `(doc_id, chunk_index)` for safe retries; TTL/GC for time-sensitive sources ([js.langchain indexing](https://js.langchain.com/v0.2/docs/how_to/indexing/)).

**Blue-green reindex:** chunking or embedding-model changes build a new `index_version`, then an atomic swap — zero downtime ([bigdataboutique](https://bigdataboutique.com/blog/rag-pipeline-end-to-end-architecture-guide)).

**Scale-out path:** if vectors exceed ~50 M or blue-green alias ergonomics are needed, move to **OpenSearch/Elasticsearch** (single system for BM25 + kNN + ACL filter + alias reindex) or **Qdrant** (dense) + OpenSearch (sparse).

### D8 — Hybrid retrieval with RRF (design now, land in Phase 3)
Run dense and sparse **in parallel**, fuse with **Reciprocal Rank Fusion (k≈60)** — rank-based, parameter-free, robust to score-distribution drift. Reported recall gain 65–78% → **91% @10** ([supermemory](https://supermemory.ai/blog/hybrid-search-guide/), [arxiv 2604.01733](https://arxiv.org/pdf/2604.01733)). Metadata / ACL pre-filtering (not post-filtering). Rerank top-50–100 → top-5 (+5–15 NDCG@10, +100–300 ms). BM25 hits are now DB rows with metadata, so the current "BM25 results can't be cited" gap disappears.

### D9 — Observability and evaluation as a CI gate
- **Structured logging** (structlog / JSON) + **OpenTelemetry** traces per stage: parse ms, chunk count, embed ms, index ms, outcome.
- **Metrics:** ingestion throughput, failure rate, queue depth, DLQ size, freshness lag, per-stage p50/p95.
- **Eval:** keep RAGAS but add (a) a curated **golden set** of 50–500 query/context/answer triples, not only synthetic; (b) **offline regression on every PR**, blocking merges that regress context-recall or faithfulness past a threshold; (c) online **LLM-as-judge** sampling on ≥1% of traffic; (d) promote production failures into the regression set ([bigdataboutique](https://bigdataboutique.com/blog/rag-pipeline-end-to-end-architecture-guide), [Arize](https://arize.com/blog/ragas-how-to-evaluate-rag-pipeline-phoenix/)). Wire **Arize Phoenix** or **Langfuse** for tracing + online eval. Fix `backend/scripts/evaluate_rag.py` to call the real retrieval pipeline instead of re-implementing it.

### D10 — Packaging and deployment
12-factor layered config (env > `.env` > defaults), **secrets from a secret manager** — the repo's `.env` currently holds live Groq + OpenAI keys; those should be rotated and moved out. Split containers: API / ingestion worker(s) / queue, scaled independently. Backing services: Postgres, Redis, object store (MinIO/S3). CI: `ruff` + `mypy` + `pytest` (no tests exist today) + eval gate + image build. **Alembic** migrations.

## 5. Technology choices

| Concern | Choice | Alternative / escalate to |
|---|---|---|
| Job queue | **arq** (Redis) | Temporal (durable multi-hour orchestration) |
| Object store | **MinIO** (S3 API) | AWS S3 / GCS |
| PDF parse | **Docling** (local) | LlamaParse (managed), Azure Document Intelligence |
| Multi-format parse | **Unstructured** (already a dep) | — |
| Medical imaging | **pydicom** | — |
| PII/PHI | **Microsoft Presidio** (opt-in stage) | AWS Comprehend Medical |
| Chunk context | **Contextual Retrieval** via cheap LLM + prompt caching | — |
| Text embeddings | **bge-large-en-v1.5** / **e5-large-v2** (self-host) | Voyage, Cohere Embed 4, OpenAI 3-large |
| Image retrieval | **CLIP/SigLIP** or **VLM caption-and-index** | ColPali / ColQwen |
| Dense + sparse + registry | **Postgres** (pgvector + FTS / `pg_search`) | OpenSearch (>50 M vectors), Qdrant + OpenSearch |
| Fusion | **RRF (k=60)** | learned weighting / normalization processors |
| Rerank | keep **CrossEncoder ms-marco-MiniLM** | BGE-reranker-v2, Cohere Rerank 3.5 |
| Tracing / eval | **Langfuse** or **Arize Phoenix** + **RAGAS** | LangSmith |
| Migrations | **Alembic** | — |
| Lint / types / test | **ruff** / **mypy** / **pytest** | — |

## 6. Phased migration — each phase independently shippable

| Phase | Goal | Key deliverables | Rough effort |
|---|---|---|---|
| **0 — Foundations** | No behavior change; make the codebase safe to refactor | `ruff`/`mypy`/`pytest` + CI; Alembic; structlog; layered settings; rotate & externalise secrets; lazy-init / DI for `DocumentProcessor` & `rag_service` (stop heavy work at import) | ~1 wk |
| **1 — Async ingestion + registry + idempotency** | Kill the event-loop block and the duplication bug | arq + Redis worker; `POST /api/v1/documents` → 202 + job; `documents`/`chunks`/`assets` tables in Postgres (vectors stay in Chroma for now); SHA-256 idempotency; deterministic chunk IDs; `GET /documents/{id}` status; `DELETE` + re-ingest; input validation (size / MIME magic bytes / page cap / encrypted); DLQ + backoff; **replace `corpus.json` with Postgres FTS** | ~2–3 wks |
| **2 — Parser registry + formats** | Stop being PDF-only | canonical `ParsedDocument`; registry; Docling (PDF) + PyMuPDF images (filtered/deduped) + Unstructured (Office/HTML/MD) + pydicom (DICOM) + standalone images; layout-aware chunking; OCR for scanned PDFs; per-format golden fixtures | ~2–3 wks |
| **3 — Retrieval quality** | Modern retrieval | split text vs image embeddings; migrate vectors into **pgvector** (retire Chroma); hybrid dense∥sparse + **RRF**; **Contextual Retrieval** at ingestion; rerank top-100→5; blue-green reindex via `index_version` | ~2–3 wks |
| **4 — Compliance + multi-tenant** *(only if clinical/PHI data enters scope)* | HIPAA-ready | Presidio PHI de-id stage (gated by `contains_phi`); ACL / tenant pre-filtering at retrieval; audit log; encryption at rest; deployment notes for BAA-covered infra | ~2–4 wks |
| **5 — Observability + eval gates + scale** | Keep it honest under load | Langfuse/Phoenix tracing; golden set + CI eval gate; online LLM-judge sampling; metrics + alerts; load test; Temporal migration *if* ingestion SLAs require; OpenSearch *if* >50 M vectors | ongoing |

## 7. What gets rewritten vs kept

**Rewritten**
- `backend/app/services/document_processor.py` → new `backend/app/ingestion/` package (`sources/`, `parsers/`, `pipeline.py`, `registry.py`, `models.py`)
- `backend/app/db/vectordb.py` → `backend/app/db/index.py` (pgvector + FTS, dual text/image namespaces)
- `backend/data/corpus.json` mechanism → **deleted** (Postgres FTS)
- `backend/app/api/routes/upload.py` → `backend/app/api/routes/documents.py` (async, 202 + job, status, delete, list)
- Retrieval half of `backend/app/services/rag_service.py` → `backend/app/retrieval/` (hybrid + RRF + rerank)
- `backend/scripts/evaluate_rag.py` → calls the real retrieval pipeline; add golden-set harness

**Kept / lightly changed**
- FastAPI app shell, CORS, health, static-file mount for citation deep-links
- Generation half of `rag_service.py` — system prompt, medical guardrail, disclaimer formatting, SSE streaming, chat-history injection
- SQLAlchemy `ChatSession` / `ChatMessage` models — migrate SQLite → Postgres, otherwise intact
- CrossEncoder reranker (swap model later if eval justifies)
- React frontend — new endpoint paths + a document-status view; chat flow unchanged
- Docker Compose — add Postgres, Redis, MinIO, worker services

## 8. Risks & open questions

- **Docling throughput** — 17 s+ on complex PDFs. Fine for async batch ingestion; validate against the 135 MB anatomy PDF and consider page-parallelism.
- **Embedding-model swap invalidates the whole index** — must land behind the blue-green mechanism (Phase 3), not before it.
- **Contextual Retrieval adds an LLM call per chunk at ingestion** — cost is bounded (~$1/M tokens with caching) but latency isn't; needs concurrency control in the worker.
- **Is PHI ever in scope?** Determines whether Phase 4 is mandatory or dormant. If yes, it may need to move ahead of Phase 3.
- **Managed vs self-hosted** — Docling/bge/Presidio keep everything local (no new vendor, no BAA surface); LlamaParse/Voyage/Cohere trade that for quality and less ops. Decide per component.
- **pgvector ceiling** — fine now; revisit at ~50 M vectors.

## 9. Sources

- [Production RAG pipeline — end-to-end architecture guide (bigdataboutique)](https://bigdataboutique.com/blog/rag-pipeline-end-to-end-architecture-guide)
- [RAG pipeline best practices for enterprise (Unstructured)](https://unstructured.io/insights/rag-pipeline-best-practices-enterprise) · [Best practices for RAG in production (Unstructured)](https://unstructured.io/insights/rag-systems-best-practices-unstructured-data-pipeline)
- [Contextual Retrieval in AI systems (Anthropic)](https://www.anthropic.com/engineering/contextual-retrieval)
- [Docling vs LlamaParse vs Unstructured vs Reducto (Reducto)](https://llms.reducto.ai/document-parser-comparison) · [Best document parsing tools 2026 (mixpeek)](https://mixpeek.com/curated-lists/best-document-parsing-tools) · [Best LLM document parser 2025 (LlamaIndex)](https://www.llamaindex.ai/insights/best-llm-document-parser-2025)
- [Top 15 vector databases — production decision guide (Rupareliya)](https://medium.com/@pratik-rupareliya/top-15-vector-databases-in-2026-a-production-decision-guide-from-100-enterprise-deployments-dd58a04f51a5) · [Best vector databases 2026 (Firecrawl)](https://www.firecrawl.dev/blog/best-vector-databases)
- [Hybrid search guide — vectors + full-text (Supermemory)](https://supermemory.ai/blog/hybrid-search-guide/) · [From BM25 to Corrective RAG — benchmarking retrieval strategies (arXiv 2604.01733)](https://arxiv.org/pdf/2604.01733)
- [Managing data updates & synchronization (apxml)](https://apxml.com/courses/langchain-production-llm/chapter-4-production-data-retrieval/data-update-synchronization) · [LangChain indexing API reference](https://reference.langchain.com/python/langchain-core/indexing) · [How to reindex / keep vectorstore in sync (LangChain)](https://js.langchain.com/v0.2/docs/how_to/indexing/)
- [How Rapidflare built a million-document ingestion pipeline on Temporal](https://temporal.io/blog/how-rapidflare-built-a-million-document-ingestion-pipeline-for-agents-on-temporal) · [Celery vs Temporal vs BullMQ (codenicelystudio)](https://codenicelystudio.com/blog/businesses/saas/celery-vs-temporal-vs-bullmq-job-queue-comparison) · [Batch document ingestion for RAG (extend.ai)](https://www.extend.ai/resources/batch-document-ingestion-rag-knowledge-bases)
- [HIPAA-compliant RAG for clinical notes (Towards AI)](https://pub.towardsai.net/the-builders-notes-building-a-hipaa-compliant-rag-system-for-clinical-notes-b69d92448607) · [De-identify PHI before it reaches your LLM (Aptible)](https://www.aptible.com/hipaa-ai-security/phi-deidentification) · [HIPAA-compliant AI architecture guide (TechAhead)](https://www.techaheadcorp.com/blog/hipaa-compliant-ai-architecture/) · [Microsoft Presidio](https://github.com/microsoft/presidio)
- [Multimodal RAG — retrieval over images, PDFs, text (bigdataboutique)](https://bigdataboutique.com/blog/multimodal-rag-retrieval-over-images-pdfs-and-text) · [ColPali for RAG 2025 (intuitivedl)](https://medium.com/@intuitivedl/rag-with-colpali-everything-you-need-to-know-46b7bd50901b) · [Scaling Beyond Context — survey of multimodal RAG (arXiv 2510.15253)](https://arxiv.org/pdf/2510.15253)
- [Evaluating your RAG pipeline with RAGAS + Phoenix (Arize)](https://arize.com/blog/ragas-how-to-evaluate-rag-pipeline-phoenix/) · [RAGAS observability docs](https://docs.ragas.io/en/v0.3.8/howtos/observability/)
