import threading
import time
from typing import List

from common.embedding_client import get_embedding_model
from common.llm_client import get_llm
from common.logger import logger
from common.reranker_client import get_reranker
from common.text_formatting import latex_to_plain_text
from configuration.config import (
    EMBEDDING_QUERY_INSTRUCTION,
    HYBRID_SEARCH_ENABLED,
    LLM_MAX_NEW_TOKENS,
    RERANK_CANDIDATES,
    RERANK_RETRIEVAL_THRESHOLD,
    RERANK_SCORE_THRESHOLD,
    RERANKER_ENABLED,
    SEARCH_LIMIT,
    SEARCH_SCORE_THRESHOLD,
)
from configuration.constants import (
    CHAT_SERVICE_FAILED_LOG,
    LLM_INVOCATION_FAILED_LOG,
    METADATA_DOCUMENT_ID,
    METADATA_TEXT,
    NO_RELEVANT_CHUNKS_LOG,
    QUERY_RECEIVED_LOG,
    RETRIEVED_CHUNKS_LOG,
    TOP_MATCHING_SOURCE_LOG,
    QUERY_EMBEDDING_STARTED_LOG,
    QUERY_EMBEDDING_COMPLETED_LOG,
    CACHE_LOOKUP_STARTED_LOG,
    CACHE_HIT_LOG,
    CACHE_MISS_LOG,
    QDRANT_SEARCH_STARTED_LOG,
    QDRANT_SEARCH_COMPLETED_LOG,
    CONTEXT_BUILD_STARTED_LOG,
    CONTEXT_BUILD_COMPLETED_LOG,
    LLM_GENERATION_STARTED_LOG,
    LLM_GENERATION_COMPLETED_LOG,
    CACHE_WRITE_STARTED_LOG,
    CACHE_WRITE_COMPLETED_LOG,
)
from configuration.context import KNOWLEDGE_BASE_QA_PROMPT
from configuration.error_constants import (
    ANSWER_NOT_FOUND_MESSAGE,
    CHAT_SERVICE_ERROR_MESSAGE,
)
from dto.response_dto import QueryResponse
from exceptions.contentkosh_exception import ContentKoshException
from exceptions.knowledge_base_exception import KnowledgeBaseException
from exceptions.llm_exception import LLMResponseException
from exceptions.qdrant_exception import QdrantConnectionException
from exceptions.query_exception import QueryCancelledException
from repositories.kb_repository import searchChunks
from services.cache_service import cache_answer, get_cached_answer


def build_context(searchResults: List) -> str:
    contextParts = []

    for index, searchResult in enumerate(searchResults, start=1):
        payload = searchResult.payload
        source = payload.get("source", "Unknown")
        page = payload.get("page", "Unknown")
        text = payload.get(METADATA_TEXT, "")

        contextParts.append(
            f"--- Retrieved Chunk {index} ---\n"
            f"Source: {source}\n"
            f"Page: {page}\n"
            f"Content:\n{text}"
        )

    return "\n\n".join(contextParts)


def build_prompt(*, context: str, query: str) -> str:
    return KNOWLEDGE_BASE_QA_PROMPT.format(context=context, query=query)


def _retrieval_top_chunks(searchResults: List) -> List:
    """
    Keep the best SEARCH_LIMIT chunks in retrieval order. Used when reranking fails.

    Hybrid scores are RRF fusion scores, not cosine, so SEARCH_SCORE_THRESHOLD is only
    applied in dense-only mode. (In hybrid mode the dense side was already filtered.)
    """
    if HYBRID_SEARCH_ENABLED:
        return searchResults[:SEARCH_LIMIT]

    return [
        searchResult
        for searchResult in searchResults
        if searchResult.score >= SEARCH_SCORE_THRESHOLD
    ][:SEARCH_LIMIT]


def rerank_chunks(*, query: str, searchResults: List, job_id: str) -> List:
    """
    Re-score the Qdrant candidates with the cross-encoder and keep the best SEARCH_LIMIT.

    Falls back to the vector order if the reranker fails, so a query never breaks because of it.
    """
    try:
        ranked = get_reranker().rerank(query, searchResults)
    except Exception:
        logger.exception("Reranking failed. Falling back to retrieval order. job_id=%s", job_id)
        return _retrieval_top_chunks(searchResults)

    selected = [
        (searchResult, score)
        for searchResult, score in ranked
        if score >= RERANK_SCORE_THRESHOLD
    ][:SEARCH_LIMIT]

    for index, (searchResult, score) in enumerate(selected, start=1):
        logger.info(
            "[%s] [RERANK] Chunk %d | rerank_score=%.4f | retrieval_score=%.4f | source=%s | page=%s",
            job_id,
            index,
            score,
            searchResult.score,
            searchResult.payload.get("source"),
            searchResult.payload.get("page"),
        )

    logger.info(
        "Reranking kept %d of %d candidates. job_id=%s",
        len(selected),
        len(searchResults),
        job_id,
    )
    return [searchResult for searchResult, _ in selected]


def _raise_if_cancelled(cancel_event: threading.Event | None, job_id: str, stage: str) -> None:
    if cancel_event is not None and cancel_event.is_set():
        logger.info("Query cancelled before %s. job_id=%s", stage, job_id)
        raise QueryCancelledException(job_id)


# Order of the steps in the [QUERY TIMING] line.
_TIMING_STAGES = ("embedding", "cache", "retrieval", "rerank", "llm", "cache_write")


def _log_query_timing(
    *,
    job_id: str,
    outcome: str,
    total: float,
    timings: dict[str, float],
    llm_tokens: int | None,
) -> None:
    """One summary line per query: total time and how long each step that ran took."""
    parts = [f"job_id={job_id}", f"outcome={outcome}", f"total={total:.2f}s"]

    for stage in _TIMING_STAGES:
        if stage not in timings:
            continue
        part = f"{stage}={timings[stage]:.2f}s"
        if stage == "llm" and llm_tokens is not None:
            speed = llm_tokens / timings[stage] if timings[stage] > 0 else 0.0
            part += f" ({llm_tokens} tokens, {speed:.1f} tok/s)"
        parts.append(part)

    logger.info("[QUERY TIMING] %s", " | ".join(parts))


def ask_question(
    query: str,
    business_id: str,
    course_ids: list[str],
    job_id: str,
    cancel_event: threading.Event | None = None,
) -> QueryResponse:
    total_start = time.perf_counter()
    # Filled in as the query runs; logged as one [QUERY TIMING] line in the finally block.
    timings: dict[str, float] = {}
    outcome = "failed"
    llm_tokens: int | None = None

    try:
        logger.info(QUERY_RECEIVED_LOG, query)
        logger.info("Query processing started. job_id=%s Business ID=%s | Course IDs=%s", job_id, business_id, course_ids)

        embedding_start = time.perf_counter()
        logger.info(QUERY_EMBEDDING_STARTED_LOG, job_id)
        queryEmbedding = get_embedding_model().encode(EMBEDDING_QUERY_INSTRUCTION + query).tolist()
        timings["embedding"] = time.perf_counter() - embedding_start
        logger.info(QUERY_EMBEDDING_COMPLETED_LOG, job_id)
        logger.info("Query embedding generation completed. job_id=%s Dimensions=%d | duration=%.4fs", job_id, len(queryEmbedding), timings["embedding"])

        _raise_if_cancelled(cancel_event, job_id, "cache lookup")
        cache_start = time.perf_counter()
        logger.info(CACHE_LOOKUP_STARTED_LOG, job_id)
        cached = None
        cache_lookup_failed = False

        try:
            cached = get_cached_answer(query_embedding=queryEmbedding, business_id=business_id, course_ids=course_ids)
        except Exception:
            cache_lookup_failed = True
            logger.exception("Cache lookup failed. Continuing with Knowledge Base retrieval. job_id=%s", job_id)

        cache_duration = time.perf_counter() - cache_start
        timings["cache"] = cache_duration

        if cached:
            logger.info(CACHE_HIT_LOG, job_id)
            logger.info("Cache lookup completed. job_id=%s duration=%.4fs", job_id, cache_duration)
            outcome = "cache_hit"
            return QueryResponse(
                # Older cached answers may still contain LaTeX.
                answer=latex_to_plain_text(cached.answer),
                document_id=cached.document_id,
                source=cached.source,
                page=cached.page,
            )

        if not cache_lookup_failed:
            logger.info(CACHE_MISS_LOG, job_id)

        logger.info("Cache lookup completed. job_id=%s duration=%.4fs", job_id, cache_duration)

        _raise_if_cancelled(cancel_event, job_id, "Qdrant retrieval")
        retrieval_start = time.perf_counter()
        logger.info(QDRANT_SEARCH_STARTED_LOG, job_id)
        retrieval_limit = RERANK_CANDIDATES if RERANKER_ENABLED else SEARCH_LIMIT
        retrieval_threshold = RERANK_RETRIEVAL_THRESHOLD if RERANKER_ENABLED else SEARCH_SCORE_THRESHOLD
        logger.info("Qdrant retrieval started. job_id=%s Limit=%d | Hybrid=%s | Reranker=%s", job_id, retrieval_limit, HYBRID_SEARCH_ENABLED, RERANKER_ENABLED)

        try:
            searchResults = searchChunks(
                queryEmbedding=queryEmbedding,
                businessId=business_id,
                courseIds=course_ids,
                queryText=query,
                limit=retrieval_limit,
                scoreThreshold=retrieval_threshold,
            )
        except ContentKoshException as exception:
            logger.exception(CHAT_SERVICE_FAILED_LOG, exception)
            if isinstance(exception.cause, QdrantConnectionException):
                raise exception.cause
            raise KnowledgeBaseException() from exception

        retrieval_duration = time.perf_counter() - retrieval_start
        timings["retrieval"] = retrieval_duration
        logger.info(QDRANT_SEARCH_COMPLETED_LOG, job_id, len(searchResults))
        logger.info("Qdrant retrieval completed. job_id=%s duration=%.4fs", job_id, retrieval_duration)

        if RERANKER_ENABLED and searchResults:
            _raise_if_cancelled(cancel_event, job_id, "reranking")
            rerank_start = time.perf_counter()
            searchResults = rerank_chunks(query=query, searchResults=searchResults, job_id=job_id)
            timings["rerank"] = time.perf_counter() - rerank_start
            logger.info("Reranking step completed. job_id=%s duration=%.4fs", job_id, timings["rerank"])

        if not searchResults:
            logger.warning(NO_RELEVANT_CHUNKS_LOG)
            outcome = "not_found"
            return QueryResponse(answer=ANSWER_NOT_FOUND_MESSAGE)

        logger.info(RETRIEVED_CHUNKS_LOG, len(searchResults))

        for index, searchResult in enumerate(searchResults, start=1):
            logger.info(
                "[%s] [RETRIEVAL] Chunk %d | score=%.4f | source=%s | page=%s",
                job_id,
                index,
                searchResult.score,
                searchResult.payload.get("source"),
                searchResult.payload.get("page"),
            )

        documentPayload = searchResults[0].payload
        logger.info(TOP_MATCHING_SOURCE_LOG, documentPayload.get("source"))

        context_start = time.perf_counter()
        logger.info(CONTEXT_BUILD_STARTED_LOG, job_id)
        contextText = build_context(searchResults)
        logger.info(CONTEXT_BUILD_COMPLETED_LOG, job_id)
        logger.info("Context building completed. job_id=%s Characters=%d | duration=%.4fs", job_id, len(contextText), time.perf_counter() - context_start)

        prompt_start = time.perf_counter()
        logger.info("[%s] Prompt building started.", job_id)
        prompt = build_prompt(context=contextText, query=query)
        logger.info("[%s] Prompt building completed. Characters=%d | duration=%.4fs", job_id, len(prompt), time.perf_counter() - prompt_start)

        _raise_if_cancelled(cancel_event, job_id, "LLM generation")
        llm_start = time.perf_counter()
        logger.info(LLM_GENERATION_STARTED_LOG, job_id)

        try:
            llmResponse = get_llm().invoke(prompt, cancel_event=cancel_event)
        except QueryCancelledException:
            raise
        except Exception as exception:
            logger.exception(LLM_INVOCATION_FAILED_LOG, exception)
            raise LLMResponseException() from exception
        finally:
            timings["llm"] = time.perf_counter() - llm_start

        llm_tokens = getattr(llmResponse, "generated_tokens", None)
        logger.info(LLM_GENERATION_COMPLETED_LOG, job_id)
        logger.info("Knowledge Base LLM generation completed. job_id=%s Response characters=%d | duration=%.4fs", job_id, len(llmResponse.content), timings["llm"])
        # The API returns plain text, so turn any LaTeX maths into readable text.
        answer = latex_to_plain_text(llmResponse.content.strip())

        if ANSWER_NOT_FOUND_MESSAGE.lower() in answer.lower():
            logger.info("[%s] LLM returned the configured no-answer response.", job_id)
            outcome = "not_found"
            return QueryResponse(answer=ANSWER_NOT_FOUND_MESSAGE)

        logger.info("[%s] Answer generated successfully. Characters=%d", job_id, len(answer))

        # An answer that used every allowed token was probably cut off mid-sentence.
        # Return it, but don't cache it, so the same question gets a fresh try next time.
        if llm_tokens is not None and llm_tokens >= LLM_MAX_NEW_TOKENS:
            logger.warning(
                "[%s] Answer hit the token limit (%d) and may be cut off. Not caching it. "
                "Raise LLM_MAX_NEW_TOKENS if this happens often.",
                job_id,
                LLM_MAX_NEW_TOKENS,
            )
            outcome = "answered_truncated"
            return QueryResponse.from_payload(answer=answer, payload=documentPayload)

        _raise_if_cancelled(cancel_event, job_id, "cache write")
        cache_start = time.perf_counter()
        logger.info(CACHE_WRITE_STARTED_LOG, job_id)

        try:
            cache_answer(
                question=query,
                embedding=queryEmbedding,
                context=contextText,
                answer=answer,
                documentPayload=documentPayload,
                business_id=business_id,
                course_ids=course_ids,
                document_ids=list(
                    dict.fromkeys(
                        searchResult.payload.get(METADATA_DOCUMENT_ID)
                        for searchResult in searchResults
                        if searchResult.payload.get(METADATA_DOCUMENT_ID)
                    )
                ),
            )
            logger.info(CACHE_WRITE_COMPLETED_LOG, job_id)
        except Exception:
            logger.warning("Cache write failed. Returning generated answer without caching. job_id=%s", job_id)

        timings["cache_write"] = time.perf_counter() - cache_start
        logger.info("Cache write completed. job_id=%s duration=%.4fs", job_id, timings["cache_write"])

        outcome = "answered"
        return QueryResponse.from_payload(answer=answer, payload=documentPayload)

    except QueryCancelledException:
        outcome = "cancelled"
        raise
    except LLMResponseException:
        outcome = "failed_llm"
        raise
    except KnowledgeBaseException:
        outcome = "failed_knowledge_base"
        raise
    except Exception as exception:
        logger.exception(CHAT_SERVICE_FAILED_LOG, exception)
        raise KnowledgeBaseException(CHAT_SERVICE_ERROR_MESSAGE) from exception
    finally:
        _log_query_timing(
            job_id=job_id,
            outcome=outcome,
            total=time.perf_counter() - total_start,
            timings=timings,
            llm_tokens=llm_tokens,
        )