import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI

from api.routes.file_routes import router as file_router
from api.routes.health_routes import router as health_router
from api.routes.kb_routes import router as kb_router
from api.routes.upload_routes import router as upload_router
from common.exception_handler import register_exception_handlers
from common.logger import logger
from common.embedding_client import get_embedding_model
from common.llm_client import get_llm
from common.reranker_client import get_reranker
from common.sparse_embedding_client import get_sparse_model
from configuration.config import HYBRID_SEARCH_ENABLED, PRELOAD_MODELS, RERANKER_ENABLED
from configuration.constants import API_TITLE, API_VERSION
from configuration.middleware import RequestContextMiddleware


def _preload_models():
    """Load every model once at startup so the first request doesn't pay for it.

    The BM25 model is always loaded: uploads store BM25 vectors even when hybrid search is off.
    """
    try:
        logger.info("Model preloading started.")
        get_embedding_model()
        get_sparse_model()
        if RERANKER_ENABLED:
            get_reranker()
        get_llm()
        logger.info("Model preloading completed.")
    except Exception:
        logger.exception("Model preloading failed. Models will be loaded on first use.")


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("FastAPI application startup initiated")
    if PRELOAD_MODELS:
        threading.Thread(target=_preload_models, name="model-preload", daemon=True).start()
    try:
        yield
    except Exception:
        logger.exception("Application encountered an error during runtime")
        raise
    finally:
        logger.info("FastAPI application shutdown completed")


def create_app() -> FastAPI:
    app = FastAPI(
        title=API_TITLE,
        version=API_VERSION,
        lifespan=lifespan,
    )
    app.add_middleware(RequestContextMiddleware)
    register_exception_handlers(app)
    app.include_router(health_router)
    app.include_router(kb_router)
    app.include_router(upload_router)
    app.include_router(file_router)
    logger.info("FastAPI application configured successfully")
    return app


app = create_app()
