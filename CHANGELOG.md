# Changelog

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