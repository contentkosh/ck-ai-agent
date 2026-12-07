# CK AI Agent

A FastAPI service that lets you **upload PDFs** and **ask questions about them**.

It is a RAG (Retrieval-Augmented Generation) app: PDFs are split into small chunks and stored in **Qdrant**. When a question comes in, the most relevant chunks are found and a **local language model** writes the answer from them. Everything runs on your machine, in **Docker**. A GPU is optional.

## Tech Stack

| Part            | Technology                                                                                                   |
| --------------- | ------------------------------------------------------------------------------------------------------------ |
| API             | Python 3.12, FastAPI, Uvicorn                                                                                |
| Vector database | Qdrant 1.18                                                                                                  |
| PDF reading     | pypdf                                                                                                        |
| Embedding model | `BAAI/bge-base-en-v1.5` (Sentence Transformers, 768 dimensions)                                            |
| Reranker        | `BAAI/bge-reranker-v2-m3` (cross-encoder, can be turned off)                                               |
| Answer model    | `LFM2-2.6B` (Hugging Face Transformers). Set by `LLM_MODEL_NAME`; any model folder in `models/` works. |
| ML runtime      | PyTorch 2.8 (NVIDIA GPU via CUDA 12.8, or CPU)                                                               |
| Runs in         | Docker Compose (API + Qdrant)                                                                                |
| Public access   | Cloudflare quick tunnel (optional)                                                                           |

## How It Works

**Uploading a PDF**

```text
Upload PDF -> Validate (PDF type, not empty, not a duplicate)
           -> Extract text page by page -> Split into chunks
           -> Create embeddings -> Save in Qdrant
```

**Asking a question**

```text
Question -> Create embedding -> Check cache --(hit)--> Return cached answer
                                    |
                                  (miss)
                                    v
             Search Qdrant (business + courses, top 25 candidates)
                                    -> Reranker picks the best 5
                                    -> Local LLM writes answer
                                    -> Save to cache -> Return answer
```

### Why a reranker?

The embedding model is fast but rough. It turns each chunk into one vector, so similar-looking chunks often get almost the same score.

The **reranker** reads the question and each candidate chunk **together** and scores how well that chunk really answers the question. It's slower per chunk, so it only re-scores the 25 candidates Qdrant returns, then keeps the best 5 for the LLM.

To see the difference on your own PDFs, run `db_scripts/compare_retrieval.py` (see [Logs and Troubleshooting](#logs-and-troubleshooting)).

### How data is organised

- **Each business has its own Qdrant collections:**
  - Knowledge Base: `kb_{business_id}_bge`, for example `kb_mukund_bge`
  - Cache: `cache_{business_id}_bge`
- **Course IDs are tags stored on each chunk**, not separate collections.
  - One upload can tag its PDFs with several course IDs.
  - A question can search several course IDs. A chunk matches if it has **any** of them.
- **Duplicate PDFs are rejected.** A PDF is a duplicate when the same filename already exists for the same business **and** any of the same courses. The same filename is fine for a different business or for different courses.

### Cache

Answers are cached so repeated questions skip the slow LLM step.

- **Exact course match:** a cached answer is only reused for the **exact same set of course IDs**. `[a, b]` and `[b, a]` count as the same; `[a]` does not.
- **Upload clears it:** uploading a PDF clears the cached answers for those courses.
- **Delete clears it:** deleting a document clears every cached answer that used it.
- **Clear wipes it:** clearing a business's Knowledge Base also deletes its whole cache.

## Project Structure

```text
ck-ai-agent/
├── api/                  # FastAPI app and routes (upload, query, files, health)
├── common/               # Embedding model, reranker, LLM, logger, shared helpers
├── configuration/        # Settings (config.py), constants, prompt, middleware
├── database/             # Qdrant client and collection setup
├── db_scripts/           # Manual scripts to inspect, create or delete collections
├── dto/                  # Request and response models
├── exceptions/           # Custom errors
├── models/               # Local LLM folders, e.g. LFM2-2.6B (not in git)
├── repositories/         # Qdrant reads and writes (Knowledge Base and cache)
├── services/             # Business logic: ingestion, querying, cache, files, jobs
├── validators/           # Upload and query validation
├── logs/                 # application.log
├── uploads/              # Temporary upload files (deleted after processing)
├── Dockerfile            # Image for the API
├── docker-compose.yml    # Runs the API and Qdrant together
├── .dockerignore         # Keeps venv, models, logs and .env out of the image
├── requirements.txt      # Python packages (PyTorch is installed separately)
└── main.py               # Start the app
```

## Quick Start (Docker)

This is the recommended way to run the app.

You need:

- **Docker Desktop** with the WSL2 engine (Settings → General).
- **A recent NVIDIA driver**, for GPU use. Without a GPU, see "Run on CPU" below.
- **The answer model downloaded into `models/`** (see [Download the models](#download-the-models)).
- **A `.env` file** (see [Configuration](#configuration-env)). It can be empty.

### First time

```powershell
# 1. Start Docker Desktop and wait for "Engine running"

# 2. Check Docker is ready (prints a version number)
docker info --format "{{.ServerVersion}}"

# 3. Create the Qdrant data volume (only once; skip it if `docker volume ls` already lists qdrant_storage)
docker volume create qdrant_storage

# 4. Build and start Qdrant + the API (first build downloads ~3 GB, mostly PyTorch)
docker compose up -d --build

# 5. Watch the API start, then press Ctrl+C (the app keeps running).
#    The first start also downloads the embedding model and reranker (~2.7 GB).
#    Wait for these lines:
#      Local embedding model initialized successfully ... Device=cuda
#      Local reranker initialized successfully ... Device=cuda
#      Local LLM '...' initialized successfully on cuda.
#      Model preloading completed.
docker compose logs -f api

# 6. Check both containers are "Up" and the GPU is visible (should print True)
docker compose ps
docker compose exec api python -c "import torch; print(torch.cuda.is_available())"
```

> If you used Qdrant in a standalone container before (`docker run ... qdrant`), stop and remove it first (`docker stop qdrant; docker rm qdrant`), or port 6333 will be in use.

A new `qdrant_storage` volume starts empty, so upload your PDFs again. Collections are created automatically on the first upload.

Then open:

- Swagger UI (try the APIs): http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/
- Qdrant dashboard: http://localhost:6333/dashboard

### Every day after that

```powershell
# Open Docker Desktop, then:
docker compose up -d                              # no --build needed, starts in seconds
docker compose logs -f api                        # wait for "Model preloading completed.", then Ctrl+C
cloudflared tunnel --url http://127.0.0.1:8000    # only if Node needs it; run in a separate window
```

To stop: run `docker compose down` and press Ctrl+C in the cloudflared window. Your data and downloaded models are kept.

### Useful commands

| Task                                               | Command                                                    |
| -------------------------------------------------- | ---------------------------------------------------------- |
| Stop everything                                    | `docker compose down`                                    |
| Restart only the API                               | `docker compose restart api`                             |
| After changing Python code or `requirements.txt` | `docker compose up -d --build`                           |
| After changing `.env`                            | `docker compose up -d`                                   |
| See what's running                                 | `docker compose ps`                                      |
| Follow the API logs                                | `docker compose logs -f api`                             |
| See recent errors                                  | `docker compose logs --tail 100 api`                     |
| GPU usage inside the container                     | `docker compose exec api nvidia-smi`                     |
| Free disk space after many rebuilds                | `docker image prune -f` then `docker builder prune -f` |

### What the Docker setup does

- **Qdrant host:** Compose sets `QDRANT_HOST=qdrant` and `API_RELOAD=False` for the API container, overriding `.env`.
- **Shared folders:** `models/` is shared read-only and `logs/` is shared, so `logs/application.log` updates on your PC.
- **Caches and data:** the embedding model and reranker are cached in the `hf_cache` volume, so they download once. Qdrant data lives in the `qdrant_storage` volume and survives `docker compose down`.

### Run on CPU

To run without a GPU, delete the `deploy:` block under `api` in `docker-compose.yml`. Answers will be much slower.

## Download the models

**Embedding model and reranker:** downloaded automatically the first time the API starts (about 0.4 GB + 2.3 GB). In Docker they're stored in the `hf_cache` volume.

**Answer model:** must be in a folder inside `models/`, and that folder's name must match `LLM_MODEL_NAME` in `.env`. For example:

```powershell
python -c "from huggingface_hub import snapshot_download; snapshot_download(repo_id='LiquidAI/LFM2-2.6B', local_dir='models/LFM2-2.6B')"
```

Then set `LLM_MODEL_NAME=LFM2-2.6B` in `.env`. If no value is set, the code default is `LFM2-1.2B-RAG`.

If Hugging Face asks you to log in, run `hf auth login`. Never commit your token.

## Configuration (`.env`)

All settings have defaults in `configuration/config.py`. Only add the ones you want to change. Never commit a real `.env` file.

```dotenv
# Server (Docker overrides API_RELOAD to False)
API_HOST=0.0.0.0
API_PORT=8000
API_RELOAD=True

# Qdrant (Docker overrides QDRANT_HOST to "qdrant")
QDRANT_HOST=localhost
QDRANT_PORT=6333
KB_COLLECTION_PREFIX=kb_
CACHE_COLLECTION_PREFIX=cache_
SCROLL_LIMIT=5000

# Embeddings
EMBEDDING_MODEL=BAAI/bge-base-en-v1.5
EMBEDDING_DIMENSION=768
EMBEDDING_BATCH_SIZE=32

# Answer model
LLM_MODEL_NAME=LFM2-2.6B         # folder name inside models/
LLM_MAX_NEW_TOKENS=1024
LLM_REPETITION_PENALTY=1.05
PRELOAD_MODELS=True              # load the embedding model, reranker and LLM at startup instead of on the first request

# Chunking
CHUNK_SIZE=500                   # characters
CHUNK_OVERLAP=50

# Search
SEARCH_LIMIT=5                   # chunks sent to the LLM
SEARCH_SCORE_THRESHOLD=0.50      # vector cut-off when the reranker is off (or fails)

# Reranker
RERANKER_ENABLED=True
RERANKER_MODEL=BAAI/bge-reranker-v2-m3   # smaller option: BAAI/bge-reranker-base
RERANK_CANDIDATES=25             # chunks fetched from Qdrant before reranking
RERANK_RETRIEVAL_THRESHOLD=0.30  # looser vector cut-off for those candidates
RERANK_SCORE_THRESHOLD=0.0       # drop reranked chunks below this (0-1); 0 keeps all

# Validation and files
MAX_QUERY_LENGTH=1000
UPLOAD_FOLDER=uploads

# Cache
CACHE_ENABLED=True
CACHE_SIMILARITY_THRESHOLD=0.85  # how similar a question must be to reuse an answer
CACHE_TOP_K=1

# Logging
LOG_FILE_PATH=logs/application.log
```

## Expose the API (Cloudflare tunnel)

To let another server (for example the Node.js server) reach the API, run this on Windows while the app is running:

```powershell
cloudflared tunnel --url http://127.0.0.1:8000
```

- **New URL each run:** it prints a `https://<random>.trycloudflare.com` URL, which changes every time. Share the new one each time.
- **100 MB per request:** bigger requests are dropped, and Node sees `ECONNRESET`. **Upload one PDF per request.**
- **100 seconds per request:** very large PDFs can time out (error 524).
- **Original filenames:** the calling server should send the PDF's original filename. The duplicate check is based on it.

## Run without Docker (optional)

> **Windows 11 note:** if Smart App Control is on, PyTorch fails to load with `WinError 4551 ... shm.dll`. Use Docker (above) or WSL2 instead.

You need Python 3.12 and Qdrant running (`docker compose up -d qdrant` is enough).

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1        # Linux/macOS: source venv/bin/activate
python -m pip install --upgrade pip

# PyTorch: pick ONE
python -m pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cu128   # NVIDIA GPU (~6-7 GB)
python -m pip install torch==2.8.0 --index-url https://download.pytorch.org/whl/cpu     # CPU only

python -m pip install -r requirements.txt
python main.py
```

## API Endpoints

| Method     | Endpoint                     | What it does                                                      |
| ---------- | ---------------------------- | ----------------------------------------------------------------- |
| `GET`    | `/`                        | Health check                                                      |
| `POST`   | `/llm/upload`              | Upload one or more PDFs                                           |
| `POST`   | `/llm/kb/query`            | Ask a question                                                    |
| `POST`   | `/query/{job_id}/stop`     | Stop a running question                                           |
| `GET`    | `/llm/files`               | List uploaded documents for a business and its courses            |
| `DELETE` | `/llm/files/{document_id}` | Delete one document (and its cached answers)                      |
| `DELETE` | `/llm/files`               | Clear a business's whole Knowledge Base (deletes its collections) |

### Upload PDFs: `POST /llm/upload`

Multipart form data:

- `business_id`: one business ID
- `course_ids`: one or more course IDs (repeat the field or comma-separate them)
- `files`: one or more PDFs

Each file is processed on its own. The response lists the successful files in `documents` and the failed ones (invalid or duplicate) in `errors`. The `status` is one of:

- `success`: every file was ingested
- `partial_success`: some files were ingested
- `failed`: no file was ingested

### Ask a question: `POST /llm/kb/query`

```json
{
  "job_id": "job-001",
  "query": "Explain Megasporangium",
  "business_id": "Mukund",
  "course_ids": ["ncert", "upsc"]
}
```

- **`job_id`:** comes from the calling (Node.js) server and must be unique. Reusing an ID returns `409`.
- **Waits for the answer:** the request stays open until the answer is ready. To cancel it, call `POST /query/{job_id}/stop` from another request.
- **No answer:** if the PDFs don't contain the answer, the reply is `Answer not found in the Knowledge Base.`

## Logs and Troubleshooting

Logs are written to `logs/application.log`. In Docker you can also run `docker compose logs -f api`. Search for the request ID or `job_id` to follow one request.

| Problem                                                                   | What to check                                                                                                                                                                                                                |
| ------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `WinError 4551 ... An Application Control policy has blocked this file` | Windows Smart App Control is blocking PyTorch. Run the app with Docker.                                                                                                                                                      |
| `failed to connect to the docker API`                                   | Docker Desktop isn't running yet. Open it and wait until `docker info` works.                                                                                                                                              |
| `external volume "qdrant_storage" not found`                            | Run `docker volume create qdrant_storage`, or point `docker-compose.yml` at your existing volume's name.                                                                                                                 |
| `could not select device driver "nvidia"`                               | Update the NVIDIA driver and use Docker Desktop's WSL2 engine, or run on CPU (see above).                                                                                                                                    |
| `port is already allocated`                                             | Something else is using 8000 or 6333: an old `uvicorn` or the old `qdrant` container. Stop it.                                                                                                                           |
| Can't connect to Qdrant                                                   | `docker compose ps` shows `ck-qdrant` running. Outside Docker, check `QDRANT_HOST`/`QDRANT_PORT`.                                                                                                                    |
| LLM fails to load                                                         | `models/<LLM_MODEL_NAME>/` exists and has the model files, and there is enough free RAM/VRAM.                                                                                                                              |
| Node gets `ECONNRESET`                                                  | The request never reached the API. It was probably over Cloudflare's 100 MB limit, or the tunnel dropped. Send one PDF per request.                                                                                          |
| Uploads fail with "Unable to fetch records."                              | The collection was deleted outside the API (dashboard or `db_scripts`). Run `docker compose restart api`.                                                                                                                |
| Upload says the file "has already been uploaded"                          | The same filename already exists for that business and course. Delete the old document first if you want to replace it.                                                                                                      |
| "Vector dimension" error                                                  | The collection was created with a different embedding model. Clear the Knowledge Base and upload the PDFs again.                                                                                                             |
| Slow answers                                                              | Normal on CPU. Only one answer is generated at a time, so avoid many questions at once.                                                                                                                                      |
| Reranker slow or GPU out of memory                                        | Set `RERANKER_MODEL=BAAI/bge-reranker-base` (smaller) or `RERANKER_ENABLED=False` in `.env`, then run `docker compose up -d`.                                                                                        |
| Is the reranker helping?                                                  | Run `docker compose exec api python db_scripts/compare_retrieval.py <business_id> <course_ids> "question"`. It prints the vector-only top 5 next to the reranked top 5. Each `[RERANK]` log line also shows both scores. |

## Good to Know

- **Query jobs are kept in memory.** They are lost on restart and not shared between multiple workers.
- **Uploaded PDFs are not kept.** Only their chunks are stored in Qdrant, so changing chunk settings means uploading the PDFs again.
- **The Docker image is large (about 8–10 GB)** because it includes the CUDA build of PyTorch. That's normal.
- **Changelog:** see `CHANGELOG.md` for what changed in each version.
