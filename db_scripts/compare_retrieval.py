"""
Compare plain retrieval (hybrid or dense, per HYBRID_SEARCH_ENABLED) with reranked retrieval for real questions.

Usage (from the project root):
    python db_scripts/compare_retrieval.py <business_id> <course_ids> "question 1" ["question 2" ...]

    course_ids is comma-separated, e.g. "ncert,upsc".

In Docker:
    docker compose exec api python db_scripts/compare_retrieval.py 1 1 "What is megasporangium?"
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.embedding_client import get_embedding_model  # noqa: E402
from common.reranker_client import get_reranker  # noqa: E402
from configuration.config import (  # noqa: E402
    EMBEDDING_QUERY_INSTRUCTION,
    HYBRID_SEARCH_ENABLED,
    RERANK_CANDIDATES,
    RERANK_RETRIEVAL_THRESHOLD,
    RERANKER_MODEL,
    SEARCH_LIMIT,
    SEARCH_SCORE_THRESHOLD,
)
from configuration.constants import METADATA_TEXT  # noqa: E402
from repositories.kb_repository import searchChunks  # noqa: E402

PREVIEW_CHARS = 80


def _preview(point) -> str:
    text = " ".join((point.payload or {}).get(METADATA_TEXT, "").split())
    return text[:PREVIEW_CHARS]


def _describe(point) -> str:
    payload = point.payload or {}
    return f"{payload.get('source')} p{payload.get('page')}"


def compare(business_id: str, course_ids: list[str], question: str) -> None:
    embedding = get_embedding_model().encode(EMBEDDING_QUERY_INSTRUCTION + question).tolist()

    candidates = searchChunks(
        queryEmbedding=embedding,
        businessId=business_id,
        courseIds=course_ids,
        queryText=question,
        limit=RERANK_CANDIDATES,
        scoreThreshold=RERANK_RETRIEVAL_THRESHOLD,
    )

    if HYBRID_SEARCH_ENABLED:
        # RRF fusion scores aren't cosine, so no SEARCH_SCORE_THRESHOLD here.
        mode = "Hybrid (dense + BM25, RRF)"
        retrieval_top = candidates[:SEARCH_LIMIT]
        score_label = "rrf"
    else:
        mode = f"Dense only (score >= {SEARCH_SCORE_THRESHOLD})"
        retrieval_top = [point for point in candidates if point.score >= SEARCH_SCORE_THRESHOLD][:SEARCH_LIMIT]
        score_label = "vec"

    reranked_top = get_reranker().rerank(question, candidates)[:SEARCH_LIMIT]

    print("=" * 100)
    print(f"QUESTION: {question}")
    print(f"Candidates from Qdrant: {len(candidates)} (dense cosine cut-off {RERANK_RETRIEVAL_THRESHOLD})")

    print(f"\n-- {mode}, top {SEARCH_LIMIT} --")
    if not retrieval_top:
        print("   (no chunks)")
    for rank, point in enumerate(retrieval_top, start=1):
        print(f"{rank}. {score_label}={point.score:.4f} | {_describe(point)} | {_preview(point)}")

    print(f"\n-- Reranked with {RERANKER_MODEL} (top {SEARCH_LIMIT}) --")
    if not reranked_top:
        print("   (no chunks)")
    for rank, (point, score) in enumerate(reranked_top, start=1):
        print(f"{rank}. rerank={score:.4f} {score_label}={point.score:.4f} | {_describe(point)} | {_preview(point)}")
    print()


def main() -> None:
    if len(sys.argv) < 4:
        print(__doc__)
        sys.exit(1)

    business_id = sys.argv[1]
    course_ids = [course_id.strip() for course_id in sys.argv[2].split(",") if course_id.strip()]

    for question in sys.argv[3:]:
        compare(business_id, course_ids, question)


if __name__ == "__main__":
    main()
