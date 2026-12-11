# CK AI Agent

A FastAPI service that lets you **upload PDFs** and **ask questions about them**.

It is a RAG (Retrieval-Augmented Generation) app: PDFs are split into small chunks and stored in **Qdrant**. When a question comes in, the most relevant chunks are found and a **local language model** writes the answer from them. Everything runs on your machine, in **Docker**. A GPU is optional.

## Tech Stack

| Part            | Technology                                                                                                   |
| --------------- | ------------------------------------------------------------------------------------------------------------ |
| API             | Python 3.12, FastAPI, Uvicorn                                                                                |
| Vector database | Qdrant 1.18                                                                                                  |
| PDF reading     | pypdf                                                                                                        |
| Embedding model | `BAAI/bge-m3` (Sentence Transformers, 1024 dimensions, multilingual incl. Hindi)                            |
| Keyword search  | BM25 sparse vectors (`Qdrant/bm25` via fastembed), fused with the embeddings (hybrid search)               |
| Reranker        | `BAAI/bge-reranker-v2-m3` (cross-encoder, can be turned off)                                               |
| Answer model    | `LFM2-1.2B-RAG` (Hugging Face Transformers). Set by `LLM_MODEL_NAME`; any model folder in `models/` works. |
| ML runtime      | PyTorch 2.8 (NVIDIA GPU via CUDA 12.8, or CPU)                                                               |
| Runs in         | Docker Compose (API + Qdrant)                                                                                |

## How It Works

**Uploading a PDF**

```text
Upload PDF -> Validate (PDF type, not empty, not a duplicate)
           -> Extract text page by page -> Split into ~1000-character chunks
           -> Create a dense embedding + a BM25 keyword vector per chunk -> Save in Qdrant
```

**Asking a question**

```text
Question -> Create embedding -> Check cache --(hit)--> Return cached answer
                                    |
                                  (miss)
                                    v
             Hybrid search in Qdrant (business + courses):
               dense (meaning) + BM25 (exact words), fused with RRF -> top 25 candidates
                                    -> Reranker picks the best 5
                                    -> Local LLM writes answer
                                    -> Any LaTeX maths turned into plain text (e.g. \frac{a}{b} -> a/b)
                                    -> Save to cache (skipped if the answer was cut off at LLM_MAX_NEW_TOKENS) -> Return answer
```

### Why hybrid search?

The embedding model finds chunks with the same **meaning**, but it is weak on **exact words**: names, codes, formula symbols, rare terms. BM25 is the opposite: it matches exact words but not meaning.

Hybrid search runs both and merges the two ranked lists with **Reciprocal Rank Fusion (RRF)**. A chunk ranked high by either search makes the candidate list, and the reranker then decides which candidates really answer the question.

- **Thresholds:** the cosine cut-off (`RERANK_RETRIEVAL_THRESHOLD`) applies only to the dense search.
- **Scores:** fused scores are RRF scores (around 0.01–1), not cosine similarities.
- **Turning it off:** set `HYBRID_SEARCH_ENABLED=False` to go back to dense-only search. No re-upload is needed, because BM25 vectors are always stored.

### Why a multilingual embedding model?

PDFs and questions can be in different languages, for example a Hindi PDF and a question in English or Hinglish ("map toul ke bare me samjhao").

- `bge-m3` places text with the same **meaning** close together whatever the language, so an English question finds the Hindi chunks about the same topic.
- BM25 can't help here, because the question and the PDF share no words.
- The reranker (`bge-reranker-v2-m3`) is multilingual too, but it only re-scores the 25 candidates the search found. That's why the search step itself has to understand both languages.
- Hinglish (Hindi typed in English letters) is the hardest case for any model. It works much better than with an English-only model, but test your own questions.

### Why a reranker?

The embedding model is fast but rough. It turns each chunk into one vector, so similar-looking chunks often get almost the same score.

The **reranker** reads the question and each candidate chunk **together** and scores how well that chunk really answers the question. It's slower per chunk, so it only re-scores the 25 candidates Qdrant returns, then keeps the best 5 for the LLM.

To see the difference on your own PDFs, run `db_scripts/compare_retrieval.py` (see [Logs and Troubleshooting](#logs-and-troubleshooting)).

### How data is organised

- **Each business has its own Qdrant collections:**
  - Knowledge Base: `{business_id}`, for example `1` or `mukund`. Each chunk has a `dense` bge-m3 vector and a `bm25` sparse vector.
  - Cache: `{business_id}_cache`, for example `1_cache`.
  - The business ID is lower-cased, and characters other than letters, digits and `_` become `_`.
  - Collections are created only when something is written: the Knowledge Base on the first upload, the cache on the first answered question. Listing files, asking or deleting for a business with no uploads doesn't create anything.
  - If you delete a collection in the Qdrant dashboard, run `docker compose restart api` afterwards. The API remembers which collections it has already checked.
  - Older collections (`kb_{business_id}_hybrid`, `kb_{business_id}_bge`, `cache_{business_id}_bge`) were made with the previous English-only model and are no longer used. Upload those PDFs again and delete the old collections.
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
├── models/               # Local LLM folders, e.g. LFM2-1.2B-RAG (not in git)
├── repositories/         # Qdrant reads and writes (Knowledge Base and cache)
├── services/             # Business logic: ingestion, querying, cache, files, jobs
├── validators/           # Upload and query validation
├── logs/                 # application.log
├── uploads/              # Temporary upload files (deleted after processing)
├── Dockerfile            # Image for the API
├── docker-compose.yml    # Runs the API and Qdrant together
├── docker-compose.override.yml  # Dev: mounts the code into the container (loaded automatically)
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

# 4. Build the API image (first build downloads ~3 GB, mostly PyTorch)
docker compose build

# 5. Run Qdrant + the API in the background
docker compose up -d

# 6. Watch the API start, then press Ctrl+C (the app keeps running).
#    The first start also downloads the embedding model, BM25 model and reranker (~2.7 GB).
#    Wait for these lines:
#      Local embedding model initialized successfully ... Device=cuda
#      Sparse embedding model initialized successfully. Model=Qdrant/bm25
#      Local reranker initialized successfully ... Device=cuda
#      Local LLM '...' initialized successfully on cuda.
#      Model preloading completed.
docker compose logs -f api

# 7. Check ck-api shows "(healthy)" (models loaded) and the GPU is visible (should print True)
docker compose ps
docker compose exec api python -c "import torch; print(torch.cuda.is_available())"
```

> If you used Qdrant in a standalone container before (`docker run ... qdrant`), stop and remove it first (`docker stop qdrant; docker rm qdrant`), or port 6333 will be in use.

A new `qdrant_storage` volume starts empty, so upload your PDFs again. Collections are created automatically on the first upload.

Then open:

- Swagger UI (try the APIs): http://127.0.0.1:8000/docs
- Health check: http://127.0.0.1:8000/
- Ready check (200 only when every model is loaded): http://127.0.0.1:8000/ready
- Qdrant dashboard: http://localhost:6333/dashboard

### Every day after that

```powershell
# Open Docker Desktop, then:
docker compose up -d          # run (no build needed, starts in seconds)
docker compose logs -f api    # wait for "Model preloading completed.", then Ctrl+C
```

To stop: `docker compose down`. Your data and downloaded models are kept.

### The main commands

| Step          | Command                           | What it does                                                                                                                                                                        |
| ------------- | --------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Build         | `docker compose build`          | Builds the API image. Only needed the first time and after changing `requirements.txt` or the `Dockerfile`.                                                                       |
| Apply code changes | `docker compose restart api` | Restarts the API with your current code, no build needed (about a minute while the models reload).                                                                            |
| Run           | `docker compose up -d`          | Starts Qdrant and the API in the background (doesn't build).                                                                                                                        |
| Close         | `docker compose down`           | Stops and removes the containers. Data, downloaded models and images are kept.                                                                                                      |
| Delete images | `docker compose down --rmi all` | Closes the containers and deletes their images (API and Qdrant). Volumes are kept, so Qdrant data and downloaded models survive. Run **Build** before the next **Run**. |

### Useful commands

| Task                                               | Command                                                    |
| -------------------------------------------------- | ---------------------------------------------------------- |
| Restart only the API                               | `docker compose restart api`                             |
| After changing Python code                         | `docker compose restart api`                             |
| After changing `requirements.txt` or the `Dockerfile` | `docker compose build` then `docker compose up -d`  |
| After changing `.env`                            | `docker compose up -d`                                   |
| See what's running                                 | `docker compose ps`                                      |
| Follow the API logs                                | `docker compose logs -f api`                             |
| See recent errors                                  | `docker compose logs --tail 100 api`                     |
| GPU usage inside the container                     | `docker compose exec api nvidia-smi`                     |
| Free disk space after many rebuilds                | `docker image prune -f` then `docker builder prune -f` |

### What the Docker setup does

- **Qdrant host:** Compose sets `QDRANT_HOST=qdrant` and `API_RELOAD=False` for the API container, overriding `.env`.
- **Live code:** `docker-compose.override.yml`, which Compose loads automatically, mounts the code folders (`api/`, `services/`, `common/` and the rest) into the container read-only. Code changes therefore need only `docker compose restart api`, not a rebuild. Packages still live in the image, so changing `requirements.txt` or the `Dockerfile` needs `docker compose build`.
- **Shared folders:** `models/` is shared read-only and `logs/` is shared, so `logs/application.log` updates on your PC.
- **Healthcheck:** Docker calls `/ready` every 30 s. `docker compose ps` shows `starting` while the models load, then `healthy`. It allows up to 5 minutes for the first start.
- **Caches and data:** the embedding model, BM25 model and reranker are cached in the `hf_cache` volume, so they download once. Qdrant data lives in the `qdrant_storage` volume and survives `docker compose down`.

### Run on CPU

To run without a GPU, delete the `deploy:` block under `api` in `docker-compose.yml`. Answers will be much slower.

## Download the models

**Embedding model and reranker:** downloaded automatically the first time the API starts (about 2.3 GB each). In Docker they're stored in the `hf_cache` volume.

**Answer model:** must be in a folder inside `models/`, and that folder's name must match `LLM_MODEL_NAME` in `.env`. For example:

```powershell
python -c "from huggingface_hub import snapshot_download; snapshot_download(repo_id='LiquidAI/LFM2-1.2B-RAG', local_dir='models/LFM2-1.2B-RAG')"
```

Then set `LLM_MODEL_NAME=LFM2-1.2B-RAG` in `.env` (this is also the code default). Use the Python command rather than `hf download`: Smart App Control blocks the `hf.exe` launcher.

`LFM2-1.2B-RAG` (about 2.3 GB) is tuned for answering from documents and fits an 8 GB GPU together with the reranker. `LFM2-2.6B` (about 5.1 GB) also works (download it the same way and change `LLM_MODEL_NAME`), but on an 8 GB GPU it's much slower.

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
SCROLL_LIMIT=5000

# Embeddings
EMBEDDING_MODEL=BAAI/bge-m3
EMBEDDING_DIMENSION=1024
EMBEDDING_QUERY_INSTRUCTION=     # empty for bge-m3
EMBEDDING_MAX_SEQ_LENGTH=512
EMBEDDING_BATCH_SIZE=32

# Answer model
LLM_MODEL_NAME=LFM2-1.2B-RAG     # folder name inside models/
LLM_MAX_NEW_TOKENS=512
LLM_REPETITION_PENALTY=1.05
PRELOAD_MODELS=True              # load all models (embedding, BM25, reranker, LLM) at startup instead of on the first request

# Chunking
CHUNK_SIZE=1000                  # characters (changing it means uploading the PDFs again)
CHUNK_OVERLAP=150

# Search
SEARCH_LIMIT=5                   # chunks sent to the LLM
SEARCH_SCORE_THRESHOLD=0.50      # vector cut-off when the reranker is off (or fails)

# Hybrid search
HYBRID_SEARCH_ENABLED=True       # dense + BM25 fused with RRF; False = dense only
SPARSE_MODEL=Qdrant/bm25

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

| Method     | Endpoint                     | What it does                                                                |
| ---------- | ---------------------------- | --------------------------------------------------------------------------- |
| `GET`    | `/`                        | Health check (the process is up)                                            |
| `GET`    | `/ready`                   | Readiness: 200 when all models are loaded and Qdrant is reachable, else 503 |
| `POST`   | `/llm/upload`              | Upload one or more PDFs                                                     |
| `POST`   | `/llm/kb/query`            | Ask a question                                                              |
| `POST`   | `/query/{job_id}/stop`     | Stop a running question                                                     |
| `GET`    | `/llm/files`               | List uploaded documents for a business and its courses                      |
| `DELETE` | `/llm/files/{document_id}` | Delete one document (and its cached answers)                                |
| `DELETE` | `/llm/files`               | Clear a business's whole Knowledge Base (deletes its collections)           |

### Upload PDFs: `POST /llm/upload`

Multipart form data:

- `business_id`: one business ID
- `course_ids`: one or more course IDs (repeat the field or comma-separate them)
- `files`: one or more PDFs

Send each PDF with its **original filename**: the duplicate check is based on it.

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

- **`job_id`:** comes from the calling (Node.js) server and must be unique among running questions. Reusing the ID of a question that is still running returns `409`.
- **Jobs are forgotten after the answer is returned:** calling `/stop` after that returns `404`.
- **Waits for the answer:** the request stays open until the answer is ready. To cancel it, call `POST /query/{job_id}/stop` from another request.
- **No answer:** if the PDFs don't contain the answer, the reply is `Answer not found in the Knowledge Base.`
- **Unknown business or course:** checked before the question runs, and returns `404`:

  | Case | `error.code` | `error.message` |
  |---|---|---|
  | Nothing was ever uploaded for the business | `BUSINESS_NOT_FOUND` | `Business 'nobody' does not exist. Upload documents for it first.` |
  | A course ID has no documents in the business | `COURSE_NOT_FOUND` | `Course ID(s) 'chemistry' do not exist in business 'Mukund'.` |

  - Course IDs must match the upload exactly, including case: `Physics` ≠ `physics`.
  - If several course IDs are sent, any missing one is an error, and the message lists all of them.

  ```json
  {
    "success": false,
    "status": 404,
    "status_text": "Not Found",
    "error": {
      "code": "COURSE_NOT_FOUND",
      "message": "Course ID(s) 'chemistry' do not exist in business 'Mukund'."
    }
  }
  ```

## Logs and Troubleshooting

Logs are written to `logs/application.log`. In Docker you can also run `docker compose logs -f api`. Search for the request ID or `job_id` to follow one request.

Log timestamps are in Indian time (IST). To use another timezone, add `TZ=...` to `.env` (for example `TZ=UTC`) and run `docker compose up -d`.

Every question ends with one `[QUERY TIMING]` line showing the total time, the outcome, and how long each step took:

```text
[QUERY TIMING] job_id=111 | outcome=answered | total=6.12s | embedding=0.05s | cache=0.02s | retrieval=0.07s | rerank=0.21s | llm=5.74s (90 tokens, 15.7 tok/s) | cache_write=0.03s
```

- **Outcomes:** `answered`, `cache_hit`, `not_found`, `cancelled`, `failed_llm`, `failed_knowledge_base`, `failed`.
- **See only these lines:** `docker compose logs api | Select-String "QUERY TIMING"`.

| Problem                                                                   | What to check                                                                                                                                                                                                                                     |
| ------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `WinError 4551 ... An Application Control policy has blocked this file` | Windows Smart App Control is blocking PyTorch. Run the app with Docker.                                                                                                                                                                           |
| `failed to connect to the docker API`                                   | Docker Desktop isn't running yet. Open it and wait until `docker info` works.                                                                                                                                                                   |
| `external volume "qdrant_storage" not found`                            | Run `docker volume create qdrant_storage`, or point `docker-compose.yml` at your existing volume's name.                                                                                                                                      |
| `could not select device driver "nvidia"`                               | Update the NVIDIA driver and use Docker Desktop's WSL2 engine, or run on CPU (see above).                                                                                                                                                         |
| `port is already allocated`                                             | Something else is using 8000 or 6333: an old `uvicorn` or the old `qdrant` container. Stop it.                                                                                                                                                |
| Can't connect to Qdrant                                                   | `docker compose ps` shows `ck-qdrant` running. Outside Docker, check `QDRANT_HOST`/`QDRANT_PORT`.                                                                                                                                         |
| LLM fails to load                                                         | `models/<LLM_MODEL_NAME>/` exists and has the model files, and there is enough free RAM/VRAM.                                                                                                                                                   |
| Uploads fail with "Unable to fetch records."                              | The collection was deleted outside the API (dashboard or `db_scripts`). Run `docker compose restart api`.                                                                                                                                     |
| Upload says the file "has already been uploaded"                          | The same filename already exists for that business and course. Delete the old document first if you want to replace it.                                                                                                                           |
| "Vector dimension" error                                                  | The collection was created with a different embedding model. Clear the Knowledge Base and upload the PDFs again.                                                                                                                                  |
| Slow answers                                                              | Normal on CPU. Only one answer is generated at a time, so avoid many questions at once.                                                                                                                                                           |
| Reranker slow or GPU out of memory                                        | Set `RERANKER_MODEL=BAAI/bge-reranker-base` (smaller) or `RERANKER_ENABLED=False` in `.env`, then run `docker compose up -d`.                                                                                                             |
| Is the reranker helping?                                                  | Run `docker compose exec api python db_scripts/compare_retrieval.py <business_id> <course_ids> "question"`. It prints the retrieval-only top 5 (hybrid or dense) next to the reranked top 5. Each `[RERANK]` log line also shows both scores. |
| "is not a hybrid collection" or "vector size" error                       | A collection named `{business_id}` was made with an older layout or embedding model. Delete it and upload the PDFs again.                                                                                                                             |
| `ck-api` stays `unhealthy` or `starting`                            | Open http://127.0.0.1:8000/ready. The JSON shows which model hasn't loaded or whether Qdrant is unreachable. Then check `docker compose logs --tail 100 api`.                                                                                   |

## Good to Know

- **Query jobs are kept in memory.** They are lost on restart and not shared between multiple workers.
- **Uploaded PDFs are not kept.** Only their chunks are stored in Qdrant, so changing chunk settings means uploading the PDFs again.
- **The Docker image is large (about 8–10 GB)** because it includes the CUDA build of PyTorch. That's normal.
- **Changelog:** see `CHANGELOG.md` for what changed in each version.
