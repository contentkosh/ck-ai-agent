from fastapi import APIRouter
from fastapi.responses import JSONResponse

from common import embedding_client, llm_client, reranker_client, sparse_embedding_client
from common.logger import logger
from configuration.config import RERANKER_ENABLED
from configuration.constants import (
    API_TITLE,
    API_VERSION,
    HEALTH_API_LOG,
    HEALTH_ROUTE,
    READY_ROUTE,
    SERVICE_RUNNING_STATUS,
)
from database.qdrant_client_manager import client
from dto.health_response_dto import HealthResponse

router = APIRouter()

# ==========================================================
# Health Check
# ==========================================================

@router.get(
    HEALTH_ROUTE,
    response_model=HealthResponse,
)
def health() -> HealthResponse:
    """
    Health API: the process is up (models may still be loading, see /ready).
    """
    logger.info(HEALTH_API_LOG,API_TITLE,)
    return HealthResponse(
        status=SERVICE_RUNNING_STATUS,
        service=API_TITLE,
        version=API_VERSION,
    )


# ==========================================================
# Readiness Check
# ==========================================================

def _qdrant_reachable() -> bool:
    try:
        client.get_collections()
        return True
    except Exception:
        return False


@router.get(READY_ROUTE)
def ready() -> JSONResponse:
    """
    Readiness API: 200 once every model is loaded and Qdrant answers, otherwise 503.

    Only checks; it never loads a model itself. Used by the Docker healthcheck.
    """
    models = {
        "embedding": embedding_client.is_loaded(),
        "bm25": sparse_embedding_client.is_loaded(),
        "llm": llm_client.is_loaded(),
    }
    if RERANKER_ENABLED:
        models["reranker"] = reranker_client.is_loaded()

    qdrant = _qdrant_reachable()
    is_ready = qdrant and all(models.values())

    return JSONResponse(
        status_code=200 if is_ready else 503,
        content={"ready": is_ready, "models": models, "qdrant": qdrant},
    )
