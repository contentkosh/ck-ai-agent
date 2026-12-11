
import time

from fastapi import APIRouter, Depends, HTTPException

from api.dependencies import get_request_context
from common.logger import logger
from configuration.constants import (
    QUERY_KNOWLEDGE_BASE_ROUTE,
    QUERY_REQUEST_LOG,
    QUERY_SUCCESS_LOG,
)
from configuration.context import RequestContext
from dto.request_dto import QueryRequest
from dto.response_dto import QueryJobResponse, QueryResponse
from services.query_job_manager import query_job_manager
from validators.query_validator import validate_query, validate_query_scope

router = APIRouter()


@router.post(QUERY_KNOWLEDGE_BASE_ROUTE, response_model=QueryResponse)
def query_knowledge_base(
    request: QueryRequest,
    context: RequestContext = Depends(get_request_context),
) -> QueryResponse:
    """Answer a user query using the Knowledge Base."""
    request_start = time.perf_counter()
    logger.info(QUERY_REQUEST_LOG, context.request_id)
    try:
        logger.info("[%s] Knowledge Base query started. Business ID=%s | Course IDs=%s", context.request_id, request.business_id, request.course_ids)
        validation_start = time.perf_counter()
        validate_query(request.query)
        # Unknown business or course -> clear 404 instead of "Answer not found".
        validate_query_scope(request.business_id, request.course_ids)
        logger.info("[%s] Query validation completed. Duration=%.4f seconds", context.request_id, time.perf_counter() - validation_start)
        try:
            job_id = query_job_manager.create_job(
                job_id=request.job_id,
                query=request.query,
                business_id=request.business_id,
                course_ids=request.course_ids,
            )
        except ValueError as exception:
            raise HTTPException(status_code=409, detail=str(exception)) from exception
        logger.info("[%s] Query job created successfully. job_id=%s", context.request_id, job_id)
        try:
            result = query_job_manager.wait_for_result(job_id)
            job_status = query_job_manager.get_status(job_id)
        finally:
            # The result is read; drop the job so finished jobs don't pile up in memory.
            query_job_manager.remove_job(job_id)
        if job_status is None:
            raise HTTPException(status_code=500, detail="Query job was lost.")
        if job_status["status"] == "cancelled":
            raise HTTPException(status_code=409, detail=f"Query job cancelled. job_id={job_id}")
        if job_status["status"] == "failed":
            raise HTTPException(status_code=500, detail=job_status["error"] or "Query job failed.")
        if result is None:
            raise HTTPException(status_code=500, detail="Query job completed without a result.")
        logger.info(QUERY_SUCCESS_LOG, context.request_id)
        logger.info("[%s] API query request completed. job_id=%s Total duration=%.4f seconds", context.request_id, job_id, time.perf_counter() - request_start)
        return result
    except HTTPException:
        raise
    except Exception:
        logger.exception("[%s] Knowledge Base query request failed. Total duration=%.4f seconds", context.request_id, time.perf_counter() - request_start)
        raise


@router.post("/query/{job_id}/stop", response_model=QueryJobResponse)
def stop_query_job(job_id: str) -> QueryJobResponse:
    """Stop a running Knowledge Base query job."""
    result = query_job_manager.get_status(job_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Query job not found")
    query_job_manager.stop_job(job_id)
    result = query_job_manager.get_status(job_id)
    return QueryJobResponse(**result)
