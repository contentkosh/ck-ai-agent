import threading
import time

import torch
from sentence_transformers import CrossEncoder

from common.logger import logger
from configuration.config import RERANKER_MODEL
from configuration.constants import METADATA_TEXT

_reranker = None
_reranker_lock = threading.Lock()


class LocalRerankerClient:
    """Cross-encoder that scores (question, chunk) pairs together for relevance."""

    def __init__(self):
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        logger.info(
            "Local reranker initialization started. Model=%s | Device=%s",
            RERANKER_MODEL,
            self.device,
        )
        try:
            model_kwargs = {"torch_dtype": torch.float16} if self.device == "cuda" else {}
            self.model = CrossEncoder(
                RERANKER_MODEL,
                device=self.device,
                model_kwargs=model_kwargs,
            )
            logger.info(
                "Local reranker initialized successfully. Model=%s | Device=%s",
                RERANKER_MODEL,
                self.device,
            )
        except Exception:
            logger.exception("Local reranker initialization failed. Model=%s", RERANKER_MODEL)
            raise

    def rerank(self, query: str, points: list, batch_size: int = 32) -> list[tuple]:
        """
        Score each Qdrant point against the raw question (no embedding instruction).

        Returns (point, score) pairs sorted by score, highest first. Scores are 0-1.
        """
        if not points:
            return []

        start = time.perf_counter()
        pairs = [(query, (point.payload or {}).get(METADATA_TEXT, "")) for point in points]
        scores = self.model.predict(pairs, batch_size=batch_size, show_progress_bar=False)

        ranked = sorted(
            zip(points, (float(score) for score in scores)),
            key=lambda item: item[1],
            reverse=True,
        )
        logger.info(
            "Reranking completed. Model=%s | Candidates=%d | duration=%.4fs",
            RERANKER_MODEL,
            len(points),
            time.perf_counter() - start,
        )
        return ranked


def get_reranker() -> LocalRerankerClient:
    global _reranker

    if _reranker is None:
        with _reranker_lock:
            if _reranker is None:
                _reranker = LocalRerankerClient()

    return _reranker


def is_loaded() -> bool:
    return _reranker is not None
