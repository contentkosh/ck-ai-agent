import threading

from fastembed import SparseTextEmbedding
from qdrant_client.models import SparseVector

from common.logger import logger
from configuration.config import SPARSE_MODEL

_sparse_model = None
_sparse_lock = threading.Lock()


def _to_sparse_vector(embedding) -> SparseVector:
    return SparseVector(
        indices=embedding.indices.tolist(),
        values=embedding.values.tolist(),
    )


class LocalSparseEmbeddingClient:
    """BM25 keyword vectors for hybrid search. Runs on CPU (onnxruntime), no GPU needed."""

    def __init__(self):
        logger.info("Sparse embedding model initialization started. Model=%s", SPARSE_MODEL)
        try:
            self.model = SparseTextEmbedding(SPARSE_MODEL)
            logger.info("Sparse embedding model initialized successfully. Model=%s", SPARSE_MODEL)
        except Exception:
            logger.exception("Sparse embedding model initialization failed. Model=%s", SPARSE_MODEL)
            raise

    def embed_documents(self, texts: list[str]) -> list[SparseVector]:
        return [_to_sparse_vector(embedding) for embedding in self.model.embed(texts)]

    def embed_query(self, text: str) -> SparseVector:
        return _to_sparse_vector(next(iter(self.model.query_embed(text))))


def get_sparse_model() -> LocalSparseEmbeddingClient:
    global _sparse_model

    if _sparse_model is None:
        with _sparse_lock:
            if _sparse_model is None:
                _sparse_model = LocalSparseEmbeddingClient()

    return _sparse_model


def is_loaded() -> bool:
    return _sparse_model is not None
