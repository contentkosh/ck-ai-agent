# Changelog

## [0.0.5] - Hybrid Search, Bigger Chunks, Readiness Check & Query Timing

**JIRA:** CK-XXX  
**Author:** Mukund Upadhyay

### Features

#### Hybrid Search (BM25 + Dense)
- **Two searches combined:** every chunk now stores a dense BGE vector (`dense`) and a BM25 keyword vector (`bm25`, from `Qdrant/bm25` via fastembed). Queries run both and merge them with Reciprocal Rank Fusion (RRF), so exact terms such as names, codes and formulas are no longer missed.
- **Fits the existing pipeline:** the cosine cut-off applies to the dense side only, and the fused 25 candidates go to the reranker as before.
- **Configurable:** `HYBRID_SEARCH_ENABLED` (default `True`) and `SPARSE_MODEL`. BM25 vectors are always stored, so hybrid search can be switched on and off without re-uploading.
- **Comparison script:** `db_scripts/compare_retrieval.py` now compares hybrid (or dense) retrieval with the reranked result.

#### Readiness Check
- **`GET /ready`:** returns 200 only when the embedding, BM25, reranker and LLM models are loaded and Qdrant is reachable. Otherwise it returns 503 with a JSON body showing what isn't ready.
- **Docker healthcheck:** Docker Compose calls `/ready`, so `docker compose ps` shows `healthy` once the API can answer. These calls are not logged.

#### Query Timing Log
- **One summary line per question:** every question ends with a `[QUERY TIMING]` log line showing the total time, the outcome, and how long each step took (embedding, cache lookup, retrieval, rerank, LLM, cache write). Steps that didn't run are left out.
- **LLM speed:** the line also shows the number of generated tokens and tokens per second.
- **Every outcome:** it is written for `answered`, `cache_hit`, `not_found`, `cancelled`, `failed_llm`, `failed_knowledge_base` and `failed`.
- **Replaces scattered lines:** the separate "Query completed … total=" lines are removed.

#### Code Changes Without Rebuilding
- **Code mount:** new `docker-compose.override.yml`, which Compose loads automatically, mounts the code folders into the API container read-only.
- **Apply code changes:** run `docker compose restart api`. A rebuild is only needed when `requirements.txt` or the `Dockerfile` changes.

#### Question Validation: Business and Course IDs
- **Problem:** a question for a business with no uploads, or for a course ID with no documents in that business (including a different case, e.g. `Physics` vs `physics`), ran the whole search and returned `Answer not found in the Knowledge Base.`, which hid the real mistake.
- **Fix:** `POST /llm/kb/query` checks both before the query job starts (`validate_query_scope` in `validators/query_validator.py`) and returns `404`:
  - `BUSINESS_NOT_FOUND`: the business has no Knowledge Base.
  - `COURSE_NOT_FOUND`: lists every course ID with no documents in the business.
- **Details:** each course check is a `limit=1` lookup on the `course_id` index, a few ms. The checks never create collections.

#### Questions in Another Language (Multilingual Embeddings)
- **Problem:** with a Hindi PDF, Hindi questions worked but English or Hinglish questions returned "not found". The embedding model `bge-base-en-v1.5` is English-only, and BM25 needs shared words, so the search never found the Hindi chunks. The reranker is multilingual but only re-scores what the search returns.
- **Fix:** the embedding model is now `BAAI/bge-m3` (1024 dimensions, multilingual). An English or Hinglish question now finds Hindi text with the same meaning, and the reranker picks the best of it.
- **Details:** bge-m3 runs in fp16 on GPU (about 1.1 GB) with inputs capped at 512 tokens (`EMBEDDING_MAX_SEQ_LENGTH`). It needs no query instruction, so `EMBEDDING_QUERY_INSTRUCTION` is now empty by default.

### Improvements
- **Smaller, faster answer model:** the answer model is now `LFM2-1.2B-RAG` (about 2.3 GB) instead of `LFM2-2.6B` (about 5.1 GB). It is tuned for answering from documents. On an 8 GB GPU, the larger model plus the reranker ran out of GPU memory, which made both slow (about 22 s per answer). `LLM_MAX_NEW_TOKENS` is now 512, so long answers stop sooner. Download the new model into `models/LFM2-1.2B-RAG` (see README). `LFM2-2.6B` still works by changing `LLM_MODEL_NAME`.
- **Readable maths in answers:** answers to numerical questions came back in LaTeX (`\( h = 3400 \)`, `\frac{2\pi r}{T}`, `\text{m/s}`), which the API shows as raw text. The prompt now asks for plain-text formulas and a Given / Formula / Substitution / Final answer layout for numericals. Any LaTeX the model still writes is converted to plain text (`(2π × 3400)/25 m/s`, `θ = 30°`, `√3`) by `common/text_formatting.py`, for new and cached answers alike.
- **Bigger chunks:** the chunk size defaults change from 500 to 1000 characters and the overlap from 50 to 150, so definitions and explanations are no longer split across chunks.
- **Faster `GET /llm/files`:** it fetches only `document_id` and `source` from Qdrant instead of every chunk's full text.
- **Query jobs are removed once answered:** finished jobs no longer stay in memory for the life of the process.
- **BM25 model cached:** its files are kept in the `hf_cache` Docker volume (`FASTEMBED_CACHE_PATH`).
- **`db_scripts/create_collection.py`:** now creates a business's hybrid collection: `python db_scripts/create_collection.py <business_id>`.
- **README:**
  - Separate Docker commands: build (`docker compose build`), run (`docker compose up -d`), apply code changes (`docker compose restart api`), close (`docker compose down`) and delete images (`docker compose down --rmi all`).
  - Hybrid search, `/ready` and the `[QUERY TIMING]` line are documented.

### Bug Fixes
- **LLM error logging:** when the LLM failed, its error message was replaced by Python's `--- Logging error ---` because the log text had no `%s` for the error. The real error is now logged.
- **Log timestamps in UTC:** inside Docker the logs were 5 h 30 min behind local time, because the container had no timezone. The image now includes timezone data and Compose sets `TZ` (default `Asia/Kolkata`) for the API and Qdrant. It can be changed in `.env`.
- **Cut-off answers were cached:** an answer that used all `LLM_MAX_NEW_TOKENS` tokens ends mid-sentence, but it was still saved to the cache and returned for every similar question. It is now returned once with a warning in the log and not cached.
- **Empty collections created by reads:** listing files (`GET /llm/files`), asking a question or deleting a file for a business with no uploads created an empty `{business_id}` and/or `{business_id}_cache` collection in Qdrant. Reads and deletes now only check whether the collection exists (`collection_is_ready` in `database/collection_setup.py`). Collections are created only on the first upload (Knowledge Base) or the first answered question (cache).

### Removed
- **Unused constants:** `DEFAULT_CHUNK_SIZE` and `DEFAULT_CHUNK_OVERLAP`.
- **Cloudflare tunnel docs:** all Cloudflare content is removed from the README. The tunnel is not part of the documented setup.

### Breaking Changes
- **New collection names:** a Knowledge Base collection is now named after the business itself, `{business_id}` (for example `1`), with a bge-m3 `dense` vector plus `bm25` per chunk. Its cache is `{business_id}_cache` (for example `1_cache`). The `KB_COLLECTION_PREFIX` and `CACHE_COLLECTION_PREFIX` settings are removed. The older `kb_{business_id}_bge`, `kb_{business_id}_hybrid` and `cache_{business_id}_bge` collections are no longer read. **Upload all PDFs again**, then delete the old collections. Cached answers start empty.
- **New embedding model:** `BAAI/bge-m3` downloads once (about 2.3 GB) on the first start. Set `EMBEDDING_MODEL`, `EMBEDDING_DIMENSION=1024` and an empty `EMBEDDING_QUERY_INSTRUCTION` in `.env`, or remove those lines to use the defaults.
- **Job IDs:** after a question is answered its `job_id` is forgotten. `POST /query/{job_id}/stop` then returns 404, and the same `job_id` can be used again.
- **Bigger chunks:** existing documents keep their old 500-character chunks until they are uploaded again.
- **New dependency:** `fastembed==0.9.1`. Rebuild the image once with `docker compose build`, then run `docker compose up -d`.

---

## [0.0.4] - Reranker, Docker & Dependency Cleanup

**JIRA:** CK-XXX  
**Author:** Mukund Upadhyay

### Features

#### Cross-Encoder Reranking
- **Two-stage retrieval:** Qdrant returns up to `RERANK_CANDIDATES` (25) chunks with a looser vector cut-off (`RERANK_RETRIEVAL_THRESHOLD`, 0.30). The cross-encoder `BAAI/bge-reranker-v2-m3` re-scores them, and the best `SEARCH_LIMIT` (5) go to the LLM.
- **Configurable:** `RERANKER_ENABLED`, `RERANKER_MODEL` and `RERANK_SCORE_THRESHOLD`. Uses fp16 on GPU and preloads at startup with the other models.
- **Safe fallback:** if the reranker fails, the query falls back to the vector order and still answers.
- **Logging:** each kept chunk is logged with both scores (`[RERANK] rerank_score=... vector_score=...`).
- **Comparison script:** new `db_scripts/compare_retrieval.py` prints the vector-only top 5 next to the reranked top 5 for real questions.

#### Docker
- **Compose setup:** new `Dockerfile`, `docker-compose.yml` and `.dockerignore` run the API (CUDA PyTorch) and Qdrant `v1.18.2` together.
- **Data and volumes:** `models/` is mounted read-only, `logs/` is shared, the Hugging Face cache lives in a volume, and the existing `qdrant_storage` data is reused.
- **Why:** this avoids Windows Smart App Control blocking PyTorch DLLs (`WinError 4551`).

### Improvements
- **`qdrant-client` 1.15.1 → 1.18.0,** to match the Qdrant server and remove the version-mismatch warning.
- **README** rewritten around the Docker setup, with the Cloudflare tunnel limits (100 MB per request, 100 s timeout) and new troubleshooting entries.

### Removed
- **Unused packages:** `pytest`, `langchain-openai`, `langchain-text-splitters` and `bitsandbytes` from `requirements.txt`.
- **Unused settings:** `MAX_CACHE_SIZE` from `configuration/config.py`, and `MAX_CACHE_SIZE` / `MAX_FILE_SIZE` from `.env`.

---

## [0.0.3] - Local Models, Query Jobs, Upload Validation & Retrieval Improvements

**JIRA:** CK-XXX  
**Author:** Mukund Upadhyay

### Features

#### Local LLM & Embedding Models

- Replaced the hosted LLM with a local LFM model (`LFM2-1.2B-RAG`) loaded through Hugging Face Transformers.
- Switched embeddings to the local `BAAI/bge-base-en-v1.5` Sentence Transformers model with batched encoding.
- Embedding model and LLM are preloaded into memory at application startup (`PRELOAD_MODELS`).
- Removed the LLM metadata-extraction call during document upload to speed up ingestion.

#### Query Jobs & Cancellation

- Knowledge Base queries now run as jobs identified by a `job_id` supplied by the Node.js server.
- Added `POST /query/{job_id}/stop` to cancel a running query, including mid-generation.
- LLM generation is serialized so concurrent queries wait their turn instead of competing for the model.

#### Document Upload

- Multiple PDFs can be uploaded in a single request, and one document can belong to multiple course IDs.
- Added duplicate PDF validation: a PDF with the same filename is rejected if it already exists for the same `business_id` and any of the requested `course_ids`. The same filename is still allowed under a different business or a different course.
- Duplicate files are reported in the response `errors` list while the remaining files are still ingested (`partial_success`).

### Improvements

#### Semantic Cache

- Cached answers are now reused only for the exact same set of course IDs (order-independent), preventing answers from one course being served to another.
- Uploading a new document clears cached answers for the affected courses.
- Deleting a document clears every cached answer that used it, not only answers where it was the top-ranked source.

#### Retrieval & Performance

- Queries are embedded with the BGE query instruction (`EMBEDDING_QUERY_INSTRUCTION`) for better retrieval accuracy.
- Qdrant collections are checked/created once per process instead of on every request, removing two extra Qdrant calls per request.
- Added Qdrant keyword payload indexes on `course_id`, `document_id`, `source` (Knowledge Base) and the cache filter fields.
- Shortened the context sent to the LLM.

#### File Management

- Clear Knowledge Base (`DELETE /llm/files`) now deletes the business's entire Knowledge Base collection and its cache collection; both are recreated automatically on next use.

### Removed

- `GET /llm/kb` endpoint for viewing raw Knowledge Base records, together with `services/kb_service.py` and its DTO.
- LLMLingua context compression.
- LLM-based document metadata extraction service and tag validator.
- Legacy test suite, Postman collection, and sample uploaded PDFs.

### Breaking Changes

- `GET /llm/kb` no longer exists and returns 404.
- `POST /llm/kb/query` requires a `job_id` in the request body.
- Existing semantic cache entries no longer match after upgrading (new cache key format); the cache refills naturally.
- Clearing a Knowledge Base deletes the Qdrant collections. If a collection is deleted manually via `db_scripts`, restart the API.

---

## [0.0.2] - Semantic Cache & LLM Optimization

**JIRA:** CK-351
**Author:** Mukund Upadhyay

### Features

#### Semantic Answer Cache

- Implemented semantic answer caching using Qdrant.
- Added embedding-based cache retrieval before Knowledge Base search and LLM invocation.
- Added configurable semantic similarity threshold for cache matching.
- Added cache storage for user questions, embeddings, retrieved context, and generated answers.
- Added cache hit and cache miss handling to reduce unnecessary LLM calls.

#### LLM Context Optimization

- Integrated LLMLingua for context compression before LLM invocation.
- Added query-aware context compression to reduce the amount of retrieved context sent to the LLM.

### Improvements

- Improved Knowledge Base query flow by checking the semantic cache before performing vector retrieval and LLM inference.
- Improved configuration by adding configurable semantic cache settings.
- Improved code organization for cache-related services, repositories, and database utilities.

---


## [0.0.1] - Initial Release

**JIRA:** CK-350  
**Author:** Siddhidatri Singhal

### Features
- Developed Knowledge Base module using FastAPI with a layered architecture.
- Integrated Qdrant for vector storage and Sentence Transformers for embeddings.
- Added OpenRouter LLM integration for document metadata extraction and question answering.
- Implemented PDF upload, semantic chunking, embedding generation, and document ingestion.
- Added Knowledge Base search, Health Check, file management, and chatbot APIs.
- Introduced request/response DTOs, validators, structured logging, custom exceptions, and request context.
- Added environment-based configuration and utility/helper modules.

### Improvements
- Refactored API endpoints into modular route files for better maintainability.
- Replaced hardcoded document mapping with LLM-based metadata extraction.
- Improved repository structure, logging, validation, and overall code organization.

### Future Enhancements
- Hybrid search, metadata filtering, OCR support, asynchronous ingestion, authentication, and multi-format document support.