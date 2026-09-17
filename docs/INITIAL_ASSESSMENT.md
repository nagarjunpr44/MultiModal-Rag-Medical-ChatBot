# Medibot: Architecture and Production-Readiness Assessment

**Date:** 2026-09-13
**Base:** commit `2292e6a` on `feature/guardrails`, plus the uncommitted `backend/` + `frontend/` restructure.

**Scope:** I assessed the working tree as it stands, which includes the restructure. That restructure is staged, not committed, and has only been smoke-tested. The audit itself made no changes to the repository.

The data stores were read with read-only SQLite connections. The retrieval measurements ran through the app's own code, with no LLM calls. One side effect: opening the Chroma client updated the modification time of `chroma.sqlite3`. No records changed; the newest embedding is still dated 2026-08-20.

**How to read the evidence tags:**
- **[M]** measured during the audit
- **[C]** read directly in the code, config or installed library source
- **[I]** inferred
- **[U]** unknown

---

# 1. Executive Summary

- **Shape:** Medibot is a single-process FastAPI monolith (~640 lines of Python) plus a React SPA. Every heavy component is built at import time inside one process:
  - OpenCLIP ViT-B-32 on CPU, which embeds both text and images into one Chroma collection
  - an in-memory BM25 index rebuilt from `data/corpus.json` at every startup
  - a MiniLM cross-encoder reranker
  - a Groq-hosted `qwen/qwen3.6-27b` client
- **Answer path:** one dense query plus one BM25 scan feed at most 30 candidates to the reranker. The top 3 chunks go into the **system message** with the full, unbounded chat history, followed by one streamed LLM call.
- **Citations are not attribution.** They list the top-3 dense chunks with reranker score > 0, computed before generation. They don't reflect what the model actually said.
- **Ingestion:**
  - runs synchronously inside the upload request
  - is not idempotent
  - has no update or delete path
  - writes to two stores that have already drifted apart by one chunk [M]
- **Safety and access:** safety is prompt-only, with no deterministic safeguard. There is no authentication, and any client can list and read every conversation.
- **Biggest retrieval defect [M]:** OpenCLIP truncates text at 77 tokens. 96% of chunks exceed that, so the median chunk is embedded from only 38% of its tokens. Image retrieval returned zero images in 7 of 7 test queries.
- **No quality gates:** there are no tests, no CI and no structured logging. The only evaluation is 6 synthetic questions from June, which predates the current model, prompt and citations.
- **Current status:** every LLM call is rejected by Groq with a `429` rate-limit error [M]. The system does not work end to end right now.
- **Verdict:** the gaps are correctness, safety and measurability, not scale.

# 2. Current Architecture

```
Browser ─ React SPA (Vite; nginx :3000 in Docker)
  use-chat.ts ── axios ──► /api/sessions*, /api/upload
              └─ fetch ──► /api/chat/stream (SSE)
  citation <a> ──────────► /documents/<pdf>#page=N   (public static files)
        │  no auth · CORS "*"
        ▼
FastAPI · 1 uvicorn process · all singletons created at import (~19 s warm start [M])
 ├─ routes/chat.py ── SQLite history (all turns) ──┐
 │                                                 ▼
 │   services/rag_service.py : RAGService
 │     ├─ Chroma PersistentClient ─ "multimodal_knowledge_base"
 │     │    OpenCLIP ViT-B-32 · CPU · 512-d · HNSW cosine · text chunks + image URIs
 │     ├─ BM25Retriever (rank_bm25, in memory, from data/corpus.json, startup only)
 │     ├─ CrossEncoder ms-marco-MiniLM-L-6-v2 (MPS on this Mac)
 │     └─ ChatGroq qwen3.6-27b ──HTTPS──► Groq (timeout=None, retries=2, max_tokens=None)
 ├─ routes/upload.py ─► services/document_processor.py
 │     PyMuPDFLoader(page mode) → splitter(1000/200) → Chroma.add  (single batch)
 │     fitz raster extraction → data/images → Chroma.add(uris)
 │     corpus.json read-modify-write   (running BM25 index NOT refreshed)
 ├─ routes/sessions.py ─► SQLite data/medibot.db
 └─ StaticFiles /documents ─► data/raw/*.pdf

Offline: scripts/ingest_data.py · generate_test_set.py (gpt-4o-mini) · evaluate_rag.py (Ragas)
```

# 3. End-to-End Request Flow

| # | Stage | Code | Input → Output | Config / dependency | Failure behavior |
|---|---|---|---|---|---|
| 1 | Compose | `chat-composer.tsx` `handleSend` | text, optional image data URL | 8 MB image limit, client-side only (`:67`) | none |
| 2 | Session | `use-chat.ts` `sendMessage` | if there is no session: `POST /api/sessions`, title = first 30 chars | axios | generic "Failed to connect…" bubble for any error |
| 3 | Transport | `api.ts:23` `streamChat` | `fetch POST /chat/stream {query, session_id, image}` → parsed `data:` events | no abort (`onStop` not wired), no timeout | non-2xx throws; bad JSON lines are logged and skipped |
| 4 | API | `routes/chat.py:30` (sync `def`, runs in threadpool) | loads **all** prior messages for the session; inserts the user message and commits **before** retrieval | `ChatRequest`: no length limits; `image` any string | a nonexistent `session_id` is still inserted: SQLite `PRAGMA foreign_keys=0` [M], no listener enables it [C] |
| 5a | Query processing | `rag_service._retrieve_and_rerank:66` | raw question; history not used | none | exception → HTTP 500 with `str(e)` (`chat.py:50`) |
| 5b | Dense | `collection.query(query_texts, n_results=15)` | ≤15 mixed text/image hits | OpenCLIP CPU, 77-token truncation, no distance threshold | same |
| 5c | Sparse | `bm25_retriever.k=15; invoke(q)` (`:95`, mutates shared object) | ≤15 texts, no metadata | `text.split()`, case-sensitive | same |
| 5d | Merge + rerank | `:98–119` | union deduplicated by exact text (≤30) → CrossEncoder → top 3 **regardless of score** | `max_length=512` | same |
| 5e | Citations | `_build_citations`, `score > 0` (`:119`) | `{source basename, page+1}`, deduplicated | BM25 hits are skipped (no metadata) | n/a |
| 5f | Images | `:125` | first 3 URIs in dense order, re-resolved by filename | no rerank, no threshold | missing file silently skipped |
| 6 | Context + prompt | `_build_messages:150`, `_build_system_prompt:129` | System = rules + `Context Text:` with 3 **unlabeled** chunks; then history turns; then Human = [question, base64 images, user image] | prompt has no version id | n/a |
| 7 | LLM | `stream_answer:185` → `ChatGroq.stream` | lazy token iterator | temperature 0 (coerced to 1e-8), `reasoning_effort="none"`; `max_tokens=None`, `timeout=None`, `max_retries=2` [M] | see step 8 |
| 8 | Response | `event_stream` (`chat.py:52`) | `data:{content}` per token, then one `data:{citations}`; assistant message saved afterwards | Starlette `StreamingResponse` | mid-stream exception: HTTP 200 already sent, stream just ends, **no error event**, user turn left without a reply (see below) |
| 9 | Render | `use-chat.ts:73`, `message-bubble.tsx` | tokens appended; citations attached to the last message; ReactMarkdown | citation link = `DOCS_BASE_URL/documents/...#page=N` | frontend behavior on an aborted stream: **not demonstrated** |

**Current operational state [M]:** a direct call with the prompt "Say hi" failed. Groq returned "Request too large… OTPM Limit 1000, Requested 2048". My inference is that the unset `max_tokens` lets the provider assume a large completion budget.

**Evidence for the step-8 failure:**
- a `curl` stream returned an empty body [M]
- the database holds 35 user messages but only 34 assistant messages; the unanswered one is dated 2026-08-20 [M]

**The other endpoint:** `POST /api/chat` does retrieval plus a blocking `invoke`, with no history, no persistence and no user image. The frontend doesn't call it [C].

# 4. Ingestion Architecture

```
POST /api/upload (sync def)
 → check filename.endswith(".pdf")        [case-sensitive; no size/MIME/page/encryption checks]
 → write data/raw/<basename>              [same name silently overwrites the file]
 → PyMuPDFLoader: mode="page", extract_tables=None, extract_images=False   [C, installed source pdf.py:772]
 → RecursiveCharacterTextSplitter(1000, 200) per page   → chunks never cross pages [I]
 → ids "<basename>_text_<i>" → collection.add(all chunks, one call; OpenCLIP runs inside add on CPU)
 → corpus.json: load whole file → extend → rewrite (no lock, no atomic rename)
 → fitz get_images(full=True) → every raster → data/images/<name>_page<i>_img<j>.<ext>
 → ids "<basename>_img_<i>", metadata {source, type} only (no page) → collection.add(uris)
 → the running BM25 index is NOT updated
```

| Property | Current state | Evidence |
|---|---|---|
| Source types | PDF only: text layer plus embedded rasters | [C] |
| Structure preserved | No: plain text per page; no headings or sections | [C] |
| Tables | Flattened into text | [C] (`extract_tables=None`) |
| OCR | None; scanned pages would produce no text | [C] / [I] |
| Chunking | Recursive character split, 1000/200. Corpus: 8,521 chunks, median 955 chars, min 36 | [M] |
| Chunk metadata | ~17 PDF keys: `source`/`file_path` (absolute ingest-time path), `page` (0-indexed), `total_pages`, creation dates, `start_index`. No doc id, hash, version or ingest time | [M] |
| Embedding | OpenCLIP ViT-B-32 / `laion2b_s34b_b79k` (Chroma default), 512 dimensions, CPU | [C] + [M] |
| Truncation | 8,180 of 8,521 chunks (96%) exceed 77 CLIP tokens; median chunk is 204 tokens; median 37.7% of tokens embedded | [M] |
| Storage | Chroma 1.5.9 embedded (SQLite + HNSW files). The collection's `config_json_str` is `{}`, so the embedding model identity isn't stored with the index | [M] |
| Document identity | None; the filename is the implicit identity | [C] |
| Duplicate / same-name re-upload | Chroma `add` with an existing ID **silently keeps the old content**, no error. `corpus.json` still appends; the PDF is replaced. Index, BM25 and the file then disagree | [M] (in-memory Chroma test) |
| Observed drift | `corpus.json` has 8,521 chunks vs 8,520 in Chroma. The extra is a Medical_book title-page chunk at index 3390. Consistent with an ID collision, but the cause can't be proven | [M] / [I] |
| Versioning / update / delete | None; no API and no tooling | [C] |
| Re-indexing | None; changing the embedding model means a manual full re-ingest | [C] |
| Batch limit | Chroma max batch is 5,461; a 5,462-item `add` raises `ValueError`. The Anatomy PDF produced 5,130 chunks (94% of the cap) | [M] |
| Failure / retry | No transaction. Text add → corpus write → image add can fail midway, leaving partial state. A retry then hits the same-ID collision behavior above | [C] |
| Images | 1,176 extracted from 2 PDFs; no size filter or deduplication | [M] / [C] |
| Legacy data | 3 unused collections hold 6,857 of 16,553 rows (41%). One references a missing `app/data/raw/Nagarjun.pdf`. The live pipeline can't reach them | [M] |

**Classification:**
- **Synchronous:** yes, inside the request thread.
- **Asynchronous:** no.
- **Batch:** only via the sequential `scripts/ingest_data.py`.
- **Incremental:** append-only.
- **Idempotent:** no.
- **Retryable:** not safely.

# 5. Retrieval Architecture

| Aspect | Implementation | Evidence |
|---|---|---|
| Query preprocessing / rewriting / expansion | None. Follow-ups are retrieved literally: "What about its treatment?" gave top scores −1.41/−1.71/−1.72 and 0 citations | [C] + [M] |
| Metadata filtering | None (no `where`) | [C] |
| Dense | Chroma HNSW, cosine, k=15, over a mixed text+image space; distances not requested or used | [C] |
| Sparse | BM25Okapi, `text.split()`: no lowercasing or punctuation handling, k=15. "anemia symptoms" vs "Anemia Symptoms" share **0 of 15** results | [C] `bm25.py:11` + [M] |
| Hybrid / fusion | Union of both lists; rank information is discarded and the cross-encoder is the only fusion step. BM25 added 11–15 new candidates per query | [C] + [M] |
| Deduplication | Exact string match only. A BM25 copy of a Chroma chunk isn't linked to its metadata | [C] |
| Reranking | MiniLM-L-6 cross-encoder over ≤30 pairs | [C] |
| Context selection | Top 3 by rerank score, **no minimum score**. Off-topic "Who won the 2022 world cup?" had top scores around −10.8 and was still sent | [M] |
| Ordering / length | Descending score; fixed 3 chunks (~2.6k chars); no token budget | [C] |
| Parent/child | None | [C] |
| Images | Dense order only, not reranked. **0 image hits in 7 of 7 queries**, including "diagram of the heart chambers" | [M] |

**Failure-mode assessment:**

| Failure mode | Status |
|---|---|
| Relevant chunk not retrieved (dense) | Likely, given 96% of chunks are embedded from a truncated prefix [M]. Recall impact **not measured**. |
| Semantic mismatch | CLIP's text encoder is trained on image captions, not passages [I]; not measured on this corpus. |
| Exact identifier | BM25 partially mitigates it, but case and punctuation sensitivity hurts [M]. |
| Duplicate retrieval | Not present today: 0 duplicate chunks in Chroma or the corpus [M]. Arises on re-upload [C]. |
| Noisy retrieval | Confirmed: context slots are always filled even with negative scores [M]. |
| Insufficient context | Follow-up questions fail [M, 1 case]; page-bounded chunks [C]. |
| Excessive context | History is unbounded [C]; not a problem at the current maximum of 10 messages per session [M]. |
| Stale documents | BM25 is stale after an upload until restart [C]; a same-name re-upload keeps old Chroma chunks [M]. |
| Wrong version | A citation link opens the new file while the chunk text may come from the old one [I from M]. |
| Grounded but uncited | Confirmed: for "chest pain radiating to left arm…", the top chunk (score 4.17) came from BM25, so it produced 0 citations [M]. |
| Permission leakage | N/A; there is no permission model and every document is visible to everyone [C]. |

# 6. Generation Architecture

**Configuration:**
- **Model:** Groq `qwen/qwen3.6-27b`, a vision model.
- **Parameters:** temperature 0 (coerced to 1e-8 by langchain-groq), `reasoning_effort="none"`. `max_tokens`, `timeout`, fallback model and structured output are all absent. Retries are the SDK's 2 [M].
- **Prompt:** a static f-string with no version. It contains:
  - a persona ("empathetic… answer directly, confidently… as a caring doctor would")
  - a medical-only scope and a refusal rule
  - **rule 3, which allows general medical knowledge to elaborate**
  - a mandatory disclaimer footer
- **Context formatting:** retrieved text sits **inside the system message**, unlabeled (no source or page), separated by `---`. The disclaimer's separator is also `---`.
- **History:**
  - The full transcript is replayed as Human/AI turns.
  - Previous retrieval contexts are not kept, only the answers.
  - User-attached images are not persisted, so a follow-up about an image loses it [C].
- **Instruction hierarchy:** untrusted document text shares the system role with the instructions [C].
- **Citations:**
  - Computed from retrieval before generation.
  - The LLM never sees source names and isn't asked to cite.
  - Citations are emitted even when the model refuses [C] and are missing for answers grounded in BM25 chunks [M].
- **Streaming:** token-level SSE; the client can't cancel; no error event on failure.
- **Token limits:** none on input (history) or output.

**Where hallucination can originate:**

| Origin | Mechanism | Evidence |
|---|---|---|
| Retrieval | Truncated embeddings; no follow-up rewriting; negative-score chunks always injected | [M] |
| Context construction | Unlabeled chunks with no attribution; page-split passages | [C] |
| Prompt design | Rule 3 **permits** unsupported claims; the "confident" tone discourages hedging | [C] |
| Model | Unknown: the current model has never been evaluated | [U] |
| Citations | Provenance only, never validated against the answer text | [C] / [M] |
| Conversation state | Earlier answers are replayed as context, so an earlier error can be restated as fact [I]. An orphaned user turn produces two consecutive user messages [M] | |

# 7. Medical Safety

**1. Engineering mechanisms present:**
- page-level citation links
- the reranker score > 0 gate (it gates citations only, not answering)
- the README's "not a medical device" disclaimer

**2. Prompt instructions:** medical-only scope, refusal for out-of-context questions, "consult a professional", and a mandatory disclaimer.

**3. Deterministic safeguards: none.** Nothing checks for the disclaimer, refuses on low retrieval scores, detects emergencies, handles dosage questions, escalates, or logs safety events [C].

**Evidence:** 6 of 34 stored assistant replies lack the disclaimer [M]. Three were refusals, one a greeting, and two chatted about the user's name. All are dated 2026-08-20. The current guardrail prompt was committed on 2026-09-03 [M, git], so this shows the mechanism **isn't deterministic**. It does **not** give a failure rate for the current prompt.

| Area | Current state |
|---|---|
| Uncertainty | No instruction to express uncertainty; the prompt asks for confidence |
| Unsupported questions | Left to the LLM. A usable retrieval signal exists but isn't used: about −10.8 for off-topic vs 4–5.5 for relevant [M] |
| Emergencies | No handling. "Chest pain radiating to left arm…" retrieves relevant content (4.17) and would get an informational answer [M] + [C] |
| Diagnosis framing | The UI says "Secure AI Diagnostic Assistant", "Diagnosing…", "Clinical Intake", "Patient History", "New Consult" [C]. "Secure" has no auth behind it |
| Dosage / currency | No handling. The main corpus metadata shows `creationDate 2004-12-18` (Gale Encyclopedia) [M]; content age is never shown to users |
| Escalation / safety logging | None |
| Traceability | Good for dense chunks; absent for BM25 chunks and images, which have no page metadata [C] |

# 8. Data and State Architecture

| Component | Storage | Purpose | Lifecycle |
|---|---|---|---|
| Source documents | `data/raw/*.pdf` (2 files, 151 MB) | Parsing input; publicly served at `/documents` | Overwritten on same-name upload; never deleted |
| Text chunks | Chroma documents **and** `corpus.json` | Dense and BM25 retrieval | Append-only; two copies, 1-chunk drift [M] |
| Embeddings | Chroma HNSW, 512-d | Dense search | Never updated or deleted |
| Chunk metadata | Chroma | Citations | Frozen at ingest; absolute host paths |
| Images | `data/images` (1,176) plus Chroma URIs (71 also tracked in git) | Multimodal retrieval | Never deleted |
| BM25 index | Process memory | Sparse retrieval | Rebuilt at startup only |
| Legacy collections | Chroma, 41% of rows | None | Orphaned |
| Users / permissions | **Not implemented** | | |
| Conversations | SQLite `chat_sessions` (23) | Sidebar | Global; not owned by any user |
| Messages | SQLite `chat_messages` (69) with citations JSON | History and LLM context | Cascade-deleted via the ORM; attached images not stored |
| Ingestion jobs / feedback / traces | **Not implemented** | | |
| Evaluation data | `rag_testset.csv` (6), `evaluation_report.csv` (6, June) | Offline eval | Regenerated manually |
| Logs | stdout `print` plus uvicorn access log | | Not persisted |
| Model weights | Hugging Face / open_clip caches outside the repo; no Docker volume | | Re-downloaded in fresh containers [I] |
| Schema | `create_all`, no migrations | | |

**PostgreSQL is not used anywhere [C].** SQLite stores chat only, and Chroma embeds its own SQLite file. Nothing observed today needs Postgres.

# 9. Reliability Assessment

**Confirmed defects:**

| ID | Defect | Severity | Evidence |
|---|---|---|---|
| R1 | Every LLM call gets `429` (output-token limit): `max_tokens` unset | **Critical** (system down) | [M] |
| R2 | Mid-stream failure sends HTTP 200 plus a silent end of stream; user turn left without a reply | High | [M] empty stream; 1 orphaned user turn in the DB |
| R3 | Same-name re-upload silently keeps old chunks; ingestion not atomic or idempotent | High (data correctness) | [M] test + [M] drift |
| R4 | No LLM timeout (`None`), so a hung provider holds a worker thread indefinitely | Medium | [M] / [I] |
| R5 | BM25 not refreshed after upload | Medium | [C] |
| R6 | `corpus.json` read-modify-write without a lock, while uploads now run in parallel threads | Medium | [C] / [I] race |
| R7 | PDFs producing more than 5,461 chunks fail to ingest | Medium | [M] |
| R8 | `/health` is static: it doesn't check Chroma, SQLite, models or Groq; no compose healthcheck | Medium | [C] |
| R9 | Internal errors returned to clients via `str(e)`; the Groq 429 message includes the org ID | Medium | [C] + [M] |
| R10 | Unpinned `>=` requirements used by the Dockerfile; local venv has drifted from `uv.lock` | Medium | [C] + [M] |
| R11 | Messages accepted for nonexistent sessions (foreign keys off) | Low | [M] |
| R12 | ~19 s import-time startup; any model or Chroma failure stops the app from starting | Low–Medium | [M] |

**Not implemented:** request size limits, rate limiting, queueing and background jobs, dead-letter handling, circuit breaking, fallback model, graceful degradation (e.g., "service unavailable" or retrieval-only answers), client cancellation.

**Implemented but untested:** the sync-handler threadpool fix and the path-traversal guard from the restructure. They were smoke-tested only; there are no tests and no load tests.

# 10. Retrieval Quality Risks (ranked)

1. **Dense embeddings truncated at 77 tokens** for 96% of chunks [M]. Recall cost unmeasured.
2. **No retrieval ground truth**, so no change can be measured [C].
3. **Low or negative-score context always injected** [M].
4. **Follow-up questions retrieved without conversation context** [M, 1 case].
5. **Case- and punctuation-sensitive BM25** [M].
6. **Grounded-but-uncited BM25 chunks** [M, 1 case].
7. **Image retrieval effectively non-functional** in the mixed CLIP space (0 of 7) [M].
8. **Stale or wrong-version content** after re-upload; BM25 stale until restart [M] / [C].
9. **Page-bounded chunks, flattened tables, no structure** [C]; impact unmeasured.
10. **Corpus currency:** the main source is a 2004 encyclopedia [M metadata].

# 11. Performance and Cost Risks

**Measured** (dev Mac, warm, 7 queries, one run each, so small and noisy):

| Stage | Result |
|---|---|
| Dense query | median 66 ms (34–140) |
| BM25 | median 20 ms (5–64) |
| Rerank on MPS | median 200 ms (140–507) |
| Startup | ~19 s |
| Stored answers | longest 3,732 chars, mean 828 |

**Statically inferred:**
- **Per request:** 1 CLIP text encoding, 1 full BM25 scan, ≤30 cross-encoder pairs, 1 LLM call (+2 retries on failure), 3 SQLite operations. Dense and BM25 run sequentially.
- **Input tokens:** roughly a 2.1k-char system prompt + ~2.6k chars of context + **unbounded history**, where every past answer carries its disclaimer again. Base64 images are added when retrieved (0 in the sample).
- **Output tokens:** unbounded.
- **Repeated work:**
  - BM25 index rebuilt every startup
  - images read and base64-encoded per request
  - `evaluate_rag.py` retrieves twice per question

**Unknown:** LLM latency and token usage (every call gets `429`), ingestion duration and memory, CPU-only Docker latency, behavior under concurrency.

**Ranked risks:**
1. **Unbounded history and output tokens:** cost and `429`s. Already occurring.
2. **Synchronous ingestion** competing for CPU with queries in the same process [I].
3. **Reranker latency on CPU** without MPS, e.g. in Docker [I].
4. **BM25 linear scan** grows with corpus size [C].
5. **Docker cold start** with model downloads [I].

# 12. Security Risks (ranked)

| # | Risk | Severity | Evidence |
|---|---|---|---|
| S1 | No authentication or ownership: any client can list, read and delete **all** medical conversations (23 sessions exposed) | Critical if deployed beyond localhost | [C] + [M] |
| S2 | Anonymous uploads become prompt injection **placed in the system message** of relevant answers (knowledge-base poisoning) | High | [C] |
| S3 | Every uploaded PDF is publicly downloadable at `/documents` | High | [C] |
| S4 | Unbounded upload, query and image sizes: disk and memory exhaustion; PyMuPDF native parser exposed to untrusted files | Medium | [C] / [I] |
| S5 | Internal error details returned to clients (provider org ID) | Medium | [C] / [M] |
| S6 | No rate limiting: Groq quota and cost abuse | Medium | [C] |
| S7 | `image` field unvalidated: any URL string is forwarded to Groq as `image_url` | Low–Medium | [C]; provider behavior [U] |
| S8 | CORS `*` with credentials: no practical impact today (no cookies or auth), but it matters once auth exists | Low | [C] |
| S9 | Containers run as root; no resource limits | Low | [C] |

**Neutral or positive:**
- `.env` is gitignored and dockerignored.
- Queries aren't logged, a privacy side effect.
- No tool execution exists.
- react-markdown doesn't render raw HTML by default.

**Unknown:** git history hasn't been scanned for committed secrets.

# 13. Observability Gaps

| Signal | Observable? |
|---|---|
| request_id | No |
| Query | Only as a persisted chat message (streaming path with a session) |
| Retrieval candidates / dense distances | No; distances aren't even requested |
| Reranker scores | Computed, then discarded |
| Selected context | Not persisted |
| Model / prompt version | Hardcoded; not recorded per answer |
| Tokens | Groq usage metadata not captured |
| Latency | No per-stage or per-request durations |
| Errors | stderr tracebacks only; stream errors reach neither the client nor the DB |
| Citations / final response | Yes, persisted |
| Ingestion progress | `print` lines only |

**Consequence:** for a bad answer, you can't tell whether retrieval, context, prompt or model was at fault. You also can't reproduce it, because its context, model and prompt aren't stored.

# 14. Evaluation Gaps

**What exists:**
- 6 synthetic Ragas questions generated from the **first 51 corpus chunks**, which are the encyclopedia's front matter (e.g., "Who is the editor of the GALE ENCYCLOPEDIA…")
- reference answers and reference context **text**
- LLM-judged metrics using gpt-4o-mini

**Last report (June 17):**

| Metric | Score |
|---|---|
| answer_relevancy | 0.820 |
| context_precision | 1.000 |
| context_recall | 0.722 |
| faithfulness | 0.684 |

That run predates the citation logic (2026-08-20) and the current prompt and model (2026-09-03), so it is **stale**. The README claims "100% context recall", which contradicts the measured 0.722 [M].

**What's missing:**
- expected source IDs or pages, so deterministic retrieval metrics (recall@k, MRR) are impossible; BM25 entries don't even have IDs
- retrieval-only evaluation: the script always calls the LLM and needs Groq, which currently returns `429`
- realistic clinical questions
- regression tests or a CI gate
- adversarial cases: off-topic, prompt injection, emergency, dosage
- citation-correctness checks
- disclaimer and abstention compliance checks
- sample size and variance: n=6, one judge, no repeats

**Can retrieval and generation be evaluated separately?** Only weakly. The context metrics are LLM-judged against reference text, not ground-truth chunks, and can't run without generation. An embedding-model change **cannot be measured cheaply or deterministically today.**

# 15. Scalability Analysis

**Current scale [M]:** 2 PDFs, 8,520 text chunks, 1,176 images, a ~200 MB Chroma SQLite file (41% legacy), 23 sessions. Likely a single user [I].

| Dimension | What breaks | Why | Evidence |
|---|---|---|---|
| Ingestion throughput | **10x:** large PDFs hit the 5,461 batch cap; uploads occupy API threads and CPU shared with queries. **100x:** full `corpus.json` rewrite per upload | Processing lives in the request path; single `add` call; whole-file JSON | [M] / [C] |
| Embedding throughput | Linear CPU cost; truncation matters more than speed | OpenCLIP on CPU inside `add` | [M] |
| Storage | 100x corpus means ~730 MB JSON loaded and rewritten per ingest | Linear extrapolation from 7.3 MB | [I] |
| Vector index | 100x: HNSW memory inside the API process; can't be shared across replicas | Embedded Chroma | [I]; multi-process locking [U] |
| Metadata filtering | Impossible at any scale | No document IDs, versions or tenants | [C] |
| BM25 | Per-query scan and startup rebuild grow linearly; likely seconds per query at 100x | rank_bm25 scores every document | [C]; latency extrapolated [I] |
| Database | Multiple API replicas can't share a local SQLite file | File-based | [C] |
| API instances | Horizontal scaling blocked; each worker duplicates all models in memory | In-process singletons plus local files | [C] / [I] |
| Concurrency | Threads pinned by timeout-less LLM calls; shared torch model contention | anyio threadpool (default 40) | [M] timeout; [U] torch |
| LLM throughput | **Already broken at 1x**; tokens per turn grow with history | Org limit; no `max_tokens` | [M] / [C] |
| Queueing / cache / observability | Absent; failures become undiagnosable at scale | | [C] |

**What breaks first, in order:**
1. **Already at 1x:** LLM token configuration.
2. **~10x corpus:** large-PDF ingestion, BM25 staleness, re-upload correctness.
3. **More than one user:** privacy, and the single-process design.
4. **100x:** `corpus.json` plus in-memory BM25, and Chroma embedded in the API process.

# 16. Technology Assessment

| Technology | Role / problem solved | Limitations found | Verdict |
|---|---|---|---|
| FastAPI + uvicorn | Typed API, dependency injection, SSE, threadpool for sync handlers | None blocking | **Keep** |
| Pydantic / pydantic-settings | Validation and configuration | None | **Keep** |
| SQLAlchemy + SQLite | Zero-ops chat store | Foreign keys off [M]; single writer; no migrations | **Keep**. Evaluate a shared RDBMS only when there are multiple replicas or an auth schema |
| ChromaDB 1.5.9 (embedded) | HNSW vectors, metadata, image URIs | Silent keep-old on duplicate ID [M]; 5,461 batch cap [M]; model config not stored [M] | **Keep** at this scale. The problems are in how it's used, not the store |
| OpenCLIP ViT-B-32 | One embedding space for text and images | 77-token truncation (96%) [M]; 0 of 7 image hits [M] | **Evaluate → likely replace for text.** Decide with a benchmark, choosing by measured recall on this corpus |
| rank_bm25 via LangChain `BM25Retriever` | Lexical recall | Case-sensitive tokenization [M]; no IDs; startup rebuild; stale after upload; linear scan | **Keep the algorithm; fix preprocessing and IDs.** Evaluate a persistent full-text index (SQLite FTS5, already in stdlib) only if staleness or latency is measured as a problem |
| CrossEncoder MiniLM-L-6 | The actual fusion step; its score doubles as an abstention signal | Dominates retrieval latency [M]; trained on general web search [I] | **Keep** |
| LangChain (core, community, splitters, groq) | Loader, splitter, BM25, messages, Groq wrapper | `timeout=None` and no `max_tokens` by default [M]; thin usage with no chains | **Keep.** The needed controls are wrapper parameters, so replacement isn't justified |
| Groq qwen3.6-27b | Fast hosted vision LLM | Account output-token limit exceeded [M]; never evaluated | **Keep provider; fix config; evaluate model** |
| PyMuPDF / PyMuPDFLoader | Local PDF text and image extraction | No OCR; tables flattened; decorative images kept | **Keep.** Try the installed `extract_tables` option only if eval shows table questions failing |
| Ragas + gpt-4o-mini | LLM-judged offline eval | 6 stale questions; no ID-based metrics | **Keep as secondary;** add deterministic retrieval metrics first |
| React 19 / Vite / Tailwind / axios / react-markdown | SPA | None demonstrated | **Keep** |
| Docker / compose / nginx | Packaging | Unpinned deps, root user, no healthcheck, no model cache volume, API URL baked in as `localhost` | **Keep; fix config** |
| uv + `uv.lock` + `requirements.txt` | Dependencies | Two sources of truth; measured drift | **Keep uv;** evaluate using the lockfile for Docker |
| langchain-google-vertexai, unstructured, streamlit | None: zero imports [M] | Image size and supply-chain surface | **Remove (low priority)** |

**Not recommended, because no requirement for them was demonstrated:** Postgres/pgvector, Redis/queues, MinIO, Docling, Qdrant, Pinecone, Elasticsearch, OpenSearch, LangGraph/agents, GraphRAG, a tracing platform.

`docs/INGESTION_UPGRADE_PLAN.md` proposes many of these. Some of its premises are now stale: the async-route blocking was fixed in the restructure. Others are unmeasured. Treat it as a list of hypotheses, not a plan.

# 17. Recommended Improvement Order

### P0: critical

**P0.1: LLM unusable**
- **Problem:** Groq rejects every call with `429` (output-token limit).
- **Evidence:** [M] error text; `max_tokens=None`.
- **Why it matters:** nothing works end to end.
- **Change:** set `max_tokens` and an explicit timeout on `ChatGroq`. Size the cap from stored answer lengths: the longest is 3,732 chars, roughly 900 tokens [I].
- **Benefit:** the app works; cost and latency are bounded.
- **Complexity:** trivial.
- **Implement now:** **yes**.

**P0.2: Silent stream failures**
- **Problem:** errors arrive as HTTP 200 plus an empty stream, leaving user turns without replies.
- **Evidence:** [M].
- **Why it matters:** users can't tell a failure from an empty answer, and history becomes inconsistent.
- **Change:** catch errors in `event_stream`, emit a generic `{"error"}` event, keep history consistent, and show the error in the UI.
- **Benefit:** failures become visible and diagnosable.
- **Complexity:** small.
- **Implement now:** **yes**.

**P0.3: Unauthenticated access to all conversations and uploads**
- **Problem:** anyone can list, read and delete every conversation, and upload documents.
- **Evidence:** [C].
- **Why it matters:** medical data exposure, plus knowledge-base poisoning.
- **Change:** first **decide the deployment model**. If localhost-only, bind to localhost and gate upload behind config. If shared, add authentication and per-user session ownership.
- **Benefit:** removes the highest-severity risks.
- **Complexity:** small for gating, medium for real auth.
- **Implement now:** **decide now.** Gate before any non-local deployment.

### P1: high-value

**P1.1: No retrieval ground truth**
- **Problem:** retrieval changes can't be measured.
- **Evidence:** [C], [M] (6 front-matter questions).
- **Why it matters:** every other retrieval change needs it.
- **Change:** 30–50 clinical questions labeled with source and page. Measure recall@k and MRR for dense, BM25, union and reranked results, with no LLM involved.
- **Benefit:** retrieval becomes measurable.
- **Complexity:** medium; labeling is the real work.
- **Implement now:** **yes, first among the P1 items**.

**P1.2: Silent re-upload corruption and store drift**
- **Problem:** re-uploading keeps old chunks, and Chroma and the BM25 corpus have diverged.
- **Evidence:** [M].
- **Why it matters:** answers and citations can come from stale or wrong-version content.
- **Change:** hash documents; derive IDs from the hash; delete-then-add on a hash change; store IDs and metadata in the BM25 corpus.
- **Benefit:** consistent stores, no stale answers, BM25 hits become citable.
- **Complexity:** small–medium.
- **Implement now:** **yes**.

**P1.3: Dense retrieval truncation**
- **Problem:** CLIP embeds only the start of most chunks.
- **Evidence:** [M] 96% of chunks truncated.
- **Why it matters:** likely the largest recall loss.
- **Change:** benchmark a longer-context text embedder against the current one using P1.1. Keep CLIP only for images if images show value.
- **Benefit:** likely the largest recall gain [I].
- **Complexity:** medium (re-ingest).
- **Implement now:** after P1.1.

**P1.4: BM25 tokenization**
- **Problem:** case- and punctuation-sensitive matching.
- **Evidence:** [M] 0 of 15 overlap.
- **Why it matters:** lexical recall misses trivially different spellings.
- **Change:** lowercase and tokenize in `preprocess_func`.
- **Benefit:** better lexical recall, measurable with P1.1.
- **Complexity:** trivial.
- **Implement now:** **yes**.

**P1.5: No deterministic abstention**
- **Problem:** off-topic and unanswerable questions still get context and an LLM call.
- **Evidence:** [M] −10.8 off-topic, −1.4 follow-up, 4–5.5 relevant.
- **Why it matters:** abstention currently depends entirely on the model.
- **Change:** if the top reranker score is below a calibrated threshold, return a fixed refusal. Don't send negative-score chunks.
- **Benefit:** deterministic abstention; fewer tokens.
- **Complexity:** small.
- **Implement now:** **yes, after calibration**.

**P1.6: Stale BM25**
- **Problem:** new uploads are invisible to sparse retrieval until restart.
- **Evidence:** [C].
- **Why it matters:** freshly uploaded documents are only half-searchable.
- **Change:** rebuild the in-process index after ingestion.
- **Benefit:** new documents are searchable immediately.
- **Complexity:** trivial.
- **Implement now:** **yes**; becomes moot after P1.2.

**P1.7: Not diagnosable**
- **Problem:** no request-level visibility.
- **Evidence:** [C] (§13).
- **Why it matters:** bad answers can't be debugged or reproduced.
- **Change:** a request ID plus one structured log line per request with candidate IDs, distances, rerank scores, selected IDs, model, a prompt-version constant, token usage, per-stage latency and errors. Store the selected IDs, model and prompt version with each answer.
- **Benefit:** answers become debuggable and reproducible.
- **Complexity:** small (stdlib logging).
- **Implement now:** **yes**.

**P1.8: Unbounded history**
- **Problem:** the full transcript is replayed every turn.
- **Evidence:** [C].
- **Why it matters:** cost and `429`s grow with every message.
- **Change:** keep the last N turns or a token budget; strip replayed disclaimers.
- **Benefit:** bounded cost and fewer `429`s.
- **Complexity:** small.
- **Implement now:** **yes**.

**P1.9: Safety is prompt-only**
- **Problem:** no deterministic safeguards.
- **Evidence:** [M] 6 of 34 replies missing the disclaimer; [C] no safeguards.
- **Why it matters:** safety behavior is unguaranteed.
- **Change:** append the disclaimer deterministically if missing; log safety events. Emergency handling needs a domain owner to define criteria and wording.
- **Benefit:** guaranteed disclaimer and an audit trail.
- **Complexity:** small.
- **Implement now:** disclaimer and logging **yes**; emergency handling **needs a decision**.

### P2: useful

| Item | Problem → change | Evidence | Complexity | Now? |
|---|---|---|---|---|
| P2.1 | Citations aren't attribution → label chunks `[source p.N]`, move them out of the system message, validate cited labels | [C] | Medium | After P1.1 and P1.7 |
| P2.2 | Prompt rule 3 and the "confident" tone → test removal against the eval | [C] | Small | With P2.1 |
| P2.3 | Follow-up questions → condense the question using history (adds an LLM call) | [M] 1 case | Medium | Only if the eval shows it matters |
| P2.4 | Input limits: size, pages, `.PDF` case, query length, image MIME/scheme | [C] | Small | Before exposing publicly |
| P2.5 | Batch Chroma adds by `get_max_batch_size()`; move ingestion to a background job with a status row in the existing SQLite | [M] cap, [C] | Trivial / medium | Batching now; background job when uploads become routine |
| P2.6 | Real health and readiness checks; compose healthcheck; model-cache volume; lockfile-pinned image; non-root user | [C] | Small | Before any deployment |
| P2.7 | Drop the 3 legacy collections (back up first) and the unused dependencies | [M] | Trivial | Yes |
| P2.8 | Generic client errors, detailed server logs | [C] | Small | Yes |
| P2.9 | UI copy ("Secure… Diagnostic") and README claims ("100% recall", "microservices") → match reality | [C] / [M] | Trivial | Yes; credibility |

### P3: future / scale (each has an explicit trigger)

- **P3.1 Shared stores:** a server-mode vector DB and/or an RDBMS. Trigger: more than one API replica or concurrent writers.
- **P3.2 Persistent lexical index:** trigger: BM25 latency or rebuild time measured as unacceptable.
- **P3.3 Queue plus workers:** trigger: multiple instances or high ingestion volume.
- **P3.4 Structure-aware parsing, OCR, tables:** trigger: eval failures on those, or new document types.
- **P3.5 Tracing platform:** trigger: P1.7 logs prove insufficient.
- **P3.6 Document permissions via metadata filtering:** trigger: multiple user groups.

# 18. What NOT to Change

- **Cross-encoder reranking:** it clearly separates relevant (4–5.5) from off-topic (−10.8) results [M]. It's the best quality lever you already have.
- **Union + rerank hybrid:** don't add RRF or learned fusion before the eval shows a need.
- **Embedded Chroma:** a 66 ms median dense query at 8.5k chunks [M]. The problems are ID and batch usage, not the store.
- **SQLite for chat:** 69 messages. There's no concurrency evidence that justifies Postgres.
- **The monolith:** there's no network boundary that would benefit from microservices. Ingestion separation is a process or job concern.
- **The SSE contract** (tokens, then one citations event): simple, and it worked when tested with a stubbed LLM.
- **Page-level citation deep links:** extend them rather than replace them.
- **Groq as provider:** the outage is configuration, not the provider.
- **PyMuPDF:** no parse failure has been observed on this corpus.
- **No agents, LangGraph or GraphRAG:** the workload is single-shot Q&A over two books, with no iterative or relational query requirement.

# 19. Unknowns

- Answer quality, latency and token usage of the current model and prompt, since every call gets `429`.
- Whether the current prompt reliably abstains and includes the disclaimer; the only evidence comes from an older prompt.
- Real retrieval recall and precision on clinical questions.
- Ingestion time and peak memory for the 135 MB PDF.
- Latency on deployment hardware (CPU-only Docker) and under concurrent load.
- Torch model thread-safety and throughput with concurrent requests (MPS and CPU).
- Chroma's behavior with multiple processes accessing the store.
- How the frontend behaves when a stream aborts mid-response.
- The intended deployment and user model: local demo or shared service.
- Whether `OPENAI_API_KEY` is set, i.e. whether the eval can be reproduced today.
- Secret exposure in git history (not scanned); `.env` contents (deliberately not read).
- Groq's image-token accounting, context window, and limits beyond the observed output-token cap.
- Redistribution rights for the PDFs served at `/documents` and the 71 extracted images committed to git.
- The root cause of the one-chunk drift between `corpus.json` and Chroma.

---

## The 5 Things I Would Investigate First

1. **Restore generation, then measure it.** Confirm that setting `max_tokens` and a timeout clears the `429` (limit 1000, requested 2048). Base the cap on real answer lengths; the stored maximum is 3,732 chars. Until then, nothing downstream can be evaluated end to end.
2. **Quantify what CLIP truncation costs.** Label 30–50 clinical questions with source and page. Measure recall@15 for dense, BM25 and reranked results. Then rerun with a longer-context text embedder. This data decides the single biggest architecture question: whether CLIP stays for text.
3. **Calibrate the reranker score as an abstention gate.** Compare top-score distributions for answerable questions (4–5.5), off-topic (−10.8), follow-ups (−1.4) and emergency or dosage prompts. The goal is to replace prompt-only refusal with a deterministic rule.
4. **Pin down document identity.** Reproduce a same-name re-upload on a scratch data directory: Chroma keeps the old chunks, the corpus appends, the PDF is replaced. Use that to explain the existing 8,521 vs 8,520 drift, then define document hashing before any other ingestion work.
5. **Establish who can reach this API.** Unauthenticated access to every medical conversation, and anonymous uploads that land in the system prompt, are the most severe risks. The right fix depends entirely on the intended deployment.

## Architecture Confidence

**~75% overall.**

- **~90% on structure and code paths.** The backend is small and was traced fully. The data-store contents were read directly. The key library defaults (truncation, duplicate IDs, batch cap, timeout, retries, BM25 tokenization, loader mode) were checked in the installed source or with small experiments.
- **~45% on runtime behavior.** Generation couldn't run because of the `429`. Performance numbers are 7 single runs on a dev Mac. There's no load test, and frontend failure paths weren't exercised. Retrieval quality is known only through proxies (truncation rate, a few score samples), not recall.

**Still missing:** a labeled retrieval set, a working LLM configuration with token and latency data, deployment-hardware measurements, and the intended deployment and user model.
