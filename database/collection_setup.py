import threading

from qdrant_client.models import (
    Distance,
    Modifier,
    PayloadSchemaType,
    SparseVectorParams,
    VectorParams,
)

from common.logger import logger
from configuration.config import EMBEDDING_DIMENSION
from configuration.constants import (
    COLLECTION_ALREADY_EXISTS_LOG,
    COLLECTION_CREATED_LOG,
    COLLECTION_SETUP_FAILED_LOG,
    DENSE_VECTOR_NAME,
    SPARSE_VECTOR_NAME,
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
    collection_name: str,
    index_fields: tuple[str, ...] = (),
    hybrid: bool = False,
) -> None:
    """Create the specified Qdrant collection if missing, validate its vector
    layout and ensure payload indexes. Runs once per collection per process.

    hybrid=True: named dense vector + BM25 sparse vector (Knowledge Base).
    hybrid=False: a single unnamed dense vector (semantic cache).
    """
    if collection_name in _verified_collections:
        return

    with _verify_lock:
        if collection_name in _verified_collections:
            return

        _create_or_validate_collection(collection_name, hybrid)
        _ensure_payload_indexes(collection_name, index_fields)
        _verified_collections.add(collection_name)


def collection_is_ready(
    collection_name: str,
    index_fields: tuple[str, ...] = (),
    hybrid: bool = False,
) -> bool:
    """Return True if the collection exists (validated and indexed), False if it doesn't.

    Unlike create_collection_if_missing, this never creates the collection. Used by
    reads and deletes, so listing files or asking a question for a business with no
    uploads doesn't leave an empty collection behind.
    """
    if collection_name in _verified_collections:
        return True

    with _verify_lock:
        if collection_name in _verified_collections:
            return True

        try:
            exists = client.collection_exists(collection_name=collection_name)
        except Exception as exception:
            logger.exception("%s: %s", COLLECTION_SETUP_FAILED_LOG, collection_name)
            raise ContentKoshException(QDRANT_CONNECTION_ERROR_MESSAGE) from exception

        if not exists:
            logger.info("Qdrant collection does not exist yet: %s", collection_name)
            return False

        _create_or_validate_collection(collection_name, hybrid)
        _ensure_payload_indexes(collection_name, index_fields)
        _verified_collections.add(collection_name)
        return True


def _create_collection(collection_name: str, hybrid: bool) -> None:
    dense_params = VectorParams(size=EMBEDDING_DIMENSION, distance=Distance.COSINE)

    if hybrid:
        client.create_collection(
            collection_name=collection_name,
            vectors_config={DENSE_VECTOR_NAME: dense_params},
            # IDF lets Qdrant turn the BM25 term frequencies into real BM25 scores.
            sparse_vectors_config={
                SPARSE_VECTOR_NAME: SparseVectorParams(modifier=Modifier.IDF)
            },
        )
    else:
        client.create_collection(
            collection_name=collection_name,
            vectors_config=dense_params,
        )


def _existing_dense_dimension(collection_name: str, collection_info, hybrid: bool) -> int:
    vectors_config = collection_info.config.params.vectors

    if not hybrid:
        if isinstance(vectors_config, dict):
            raise ValueError(
                f"Collection '{collection_name}' uses named vectors. Expected a single unnamed vector of dimension {EMBEDDING_DIMENSION}."
            )
        return vectors_config.size

    sparse_config = collection_info.config.params.sparse_vectors or {}

    if (
        not isinstance(vectors_config, dict)
        or DENSE_VECTOR_NAME not in vectors_config
        or SPARSE_VECTOR_NAME not in sparse_config
    ):
        raise ValueError(
            f"Collection '{collection_name}' is not a hybrid collection. Expected a "
            f"'{DENSE_VECTOR_NAME}' dense vector and a '{SPARSE_VECTOR_NAME}' sparse vector. "
            "Delete the collection and upload the documents again."
        )

    return vectors_config[DENSE_VECTOR_NAME].size


def _create_or_validate_collection(collection_name: str, hybrid: bool) -> None:
    logger.info("Checking Qdrant collection: %s | hybrid=%s", collection_name, hybrid)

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
            _create_collection(collection_name, hybrid)
            logger.info("%s: %s", COLLECTION_CREATED_LOG, collection_name)
            return

        collection_info = client.get_collection(collection_name)
        existing_dimension = _existing_dense_dimension(
            collection_name, collection_info, hybrid
        )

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
