import threading

from qdrant_client.models import Distance, PayloadSchemaType, VectorParams

from common.logger import logger
from configuration.config import EMBEDDING_DIMENSION
from configuration.constants import (
    COLLECTION_ALREADY_EXISTS_LOG,
    COLLECTION_CREATED_LOG,
    COLLECTION_SETUP_FAILED_LOG,
)
from configuration.error_constants import QDRANT_CONNECTION_ERROR_MESSAGE
from database.qdrant_client_manager import client
from exceptions.contentkosh_exception import ContentKoshException

# Collections already created/validated (and indexed) by this process.
# Skips repeated Qdrant round-trips on every request.
_verified_collections: set[str] = set()
_verify_lock = threading.Lock()


def forget_collection(collection_name: str) -> None:
    """Drop a collection from the verified set so the next use re-checks it.

    Called whenever the application deletes a whole collection (e.g. clear
    Knowledge Base). Collections deleted outside the app (e.g. db_scripts)
    require an API restart.
    """
    with _verify_lock:
        _verified_collections.discard(collection_name)


def _ensure_payload_indexes(collection_name: str, index_fields: tuple[str, ...]) -> None:
    for field_name in index_fields:
        try:
            client.create_payload_index(
                collection_name=collection_name,
                field_name=field_name,
                field_schema=PayloadSchemaType.KEYWORD,
            )
            logger.info(
                "Payload index ensured. Collection=%s | field=%s",
                collection_name,
                field_name,
            )
        except Exception as exception:
            logger.warning(
                "Payload index creation skipped. Collection=%s | field=%s | error=%s",
                collection_name,
                field_name,
                exception,
            )


def create_collection_if_missing(
    collection_name: str, index_fields: tuple[str, ...] = ()
) -> None:
    """Create the specified Qdrant collection if missing, validate its vector
    dimension and ensure payload indexes. Runs once per collection per process."""
    if collection_name in _verified_collections:
        return

    with _verify_lock:
        if collection_name in _verified_collections:
            return

        _create_or_validate_collection(collection_name)
        _ensure_payload_indexes(collection_name, index_fields)
        _verified_collections.add(collection_name)


def _create_or_validate_collection(collection_name: str) -> None:
    logger.info("Checking Qdrant collection: %s", collection_name)

    try:
        collections = client.get_collections()
        existing_collections = [
            collection.name for collection in collections.collections
        ]

        if collection_name not in existing_collections:
            logger.info(
                "Qdrant collection does not exist. Creation started: %s",
                collection_name,
            )
            client.create_collection(
                collection_name=collection_name,
                vectors_config=VectorParams(
                    size=EMBEDDING_DIMENSION, distance=Distance.COSINE
                ),
            )
            logger.info("%s: %s", COLLECTION_CREATED_LOG, collection_name)
            return

        collection_info = client.get_collection(collection_name)
        vectors_config = collection_info.config.params.vectors

        if isinstance(vectors_config, dict):
            raise ValueError(
                f"Collection '{collection_name}' uses named vectors. Expected a single unnamed vector of dimension {EMBEDDING_DIMENSION}."
            )

        existing_dimension = vectors_config.size

        if existing_dimension != EMBEDDING_DIMENSION:
            raise ValueError(
                f"Collection '{collection_name}' has vector dimension {existing_dimension}, "
                f"but the configured embedding model requires {EMBEDDING_DIMENSION}. "
                "Recreate the collection and re-ingest its documents."
            )

        logger.info(
            "%s: %s | Vector dimension: %d",
            COLLECTION_ALREADY_EXISTS_LOG,
            collection_name,
            existing_dimension,
        )

    except Exception as exception:
        logger.exception("%s: %s", COLLECTION_SETUP_FAILED_LOG, collection_name)
        raise ContentKoshException(QDRANT_CONNECTION_ERROR_MESSAGE) from exception
