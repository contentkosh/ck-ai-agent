
import os
from dotenv import load_dotenv

load_dotenv()

# ==========================================================
# API SERVER
# ==========================================================

API_HOST = os.getenv("API_HOST", "0.0.0.0")
API_PORT = int(os.getenv("API_PORT", 8000))
API_RELOAD = os.getenv("API_RELOAD", "True").lower() == "true"

# ==========================================================
# QDRANT
# ==========================================================

QDRANT_HOST = os.getenv("QDRANT_HOST", "localhost")
QDRANT_PORT = int(os.getenv("QDRANT_PORT", 6333))
SCROLL_LIMIT = int(os.getenv("SCROLL_LIMIT", 5000))

# ==========================================================
# SEARCH
# ==========================================================

SEARCH_LIMIT = int(os.getenv("SEARCH_LIMIT", 5))
SEARCH_SCORE_THRESHOLD = float(os.getenv("SEARCH_SCORE_THRESHOLD", 0.50))

# ==========================================================
# EMBEDDINGS
# ==========================================================

# bge-m3 is multilingual: an English or Hinglish question can find Hindi text.
EMBEDDING_MODEL = os.getenv("EMBEDDING_MODEL", "BAAI/bge-m3")
EMBEDDING_DIMENSION = int(os.getenv("EMBEDDING_DIMENSION", 1024))
EMBEDDING_BATCH_SIZE = int(os.getenv("EMBEDDING_BATCH_SIZE", 32))
# Longest input in tokens. Chunks are about 1,000 characters, so 512 is plenty
# (bge-m3's own limit of 8,192 would only waste GPU memory).
EMBEDDING_MAX_SEQ_LENGTH = int(os.getenv("EMBEDDING_MAX_SEQ_LENGTH", 512))
# Text put in front of questions only (not document chunks). bge-m3 needs none.
# For the older English BGE models use:
# "Represent this sentence for searching relevant passages: "
EMBEDDING_QUERY_INSTRUCTION = os.getenv("EMBEDDING_QUERY_INSTRUCTION", "")

# ==========================================================
# HYBRID SEARCH
# ==========================================================

# Search with BM25 keywords and dense embeddings together, fused with RRF.
HYBRID_SEARCH_ENABLED = os.getenv("HYBRID_SEARCH_ENABLED", "True").lower() == "true"
SPARSE_MODEL = os.getenv("SPARSE_MODEL", "Qdrant/bm25")

# ==========================================================
# RERANKER
# ==========================================================

# Cross-encoder that re-scores the Qdrant candidates before they go to the LLM.
RERANKER_ENABLED = os.getenv("RERANKER_ENABLED", "True").lower() == "true"
RERANKER_MODEL = os.getenv("RERANKER_MODEL", "BAAI/bge-reranker-v2-m3")
# Chunks fetched from Qdrant before reranking (the best SEARCH_LIMIT of them go to the LLM).
RERANK_CANDIDATES = int(os.getenv("RERANK_CANDIDATES", 25))
# Looser vector cut-off used for the candidate set when the reranker is on.
RERANK_RETRIEVAL_THRESHOLD = float(os.getenv("RERANK_RETRIEVAL_THRESHOLD", 0.30))
# Drop reranked chunks scoring below this (0-1). 0 keeps all of them.
RERANK_SCORE_THRESHOLD = float(os.getenv("RERANK_SCORE_THRESHOLD", 0.07))

# ==========================================================
# QUERY VALIDATION
# ==========================================================

MAX_QUERY_LENGTH = int(os.getenv("MAX_QUERY_LENGTH", 1000))

# ==========================================================
# LOCAL LLM
# ==========================================================

LLM_MODEL_NAME = os.getenv("LLM_MODEL_NAME", "LFM2-1.2B-RAG")
LLM_MAX_NEW_TOKENS = int(os.getenv("LLM_MAX_NEW_TOKENS", 1024))
LLM_REPETITION_PENALTY = float(os.getenv("LLM_REPETITION_PENALTY", 1.05))
# Load all models (embedding, BM25, reranker, LLM) in the background at startup instead of on the first query.
PRELOAD_MODELS = os.getenv("PRELOAD_MODELS", "True").lower() == "true"

# ==========================================================
# CHUNKING
# ==========================================================

CHUNK_SIZE = int(os.getenv("CHUNK_SIZE", 1000))
CHUNK_OVERLAP = int(os.getenv("CHUNK_OVERLAP", 150))

# ==========================================================
# FILE STORAGE
# ==========================================================

UPLOAD_FOLDER = os.getenv("UPLOAD_FOLDER", "uploads")

# ==========================================================
# LOGGING
# ==========================================================

LOG_FILE_PATH = os.getenv("LOG_FILE_PATH", "logs/application.log")
LOG_MAX_BYTES = int(os.getenv("LOG_MAX_BYTES", 10 * 1024 * 1024))
LOG_BACKUP_COUNT = int(os.getenv("LOG_BACKUP_COUNT", 5))

# ==========================================================
# CACHE
# ==========================================================

CACHE_ENABLED = os.getenv("CACHE_ENABLED", "True").lower() == "true"
CACHE_SIMILARITY_THRESHOLD = float(os.getenv("CACHE_SIMILARITY_THRESHOLD", 0.90))
CACHE_TOP_K = int(os.getenv("CACHE_TOP_K", 1))