
import uuid

from common.collection_utils import build_course_key, get_cache_collection_name
from common.custom_exceptions import DatabaseException
from common.logger import logger
from configuration.config import CACHE_TOP_K
from configuration.constants import (
    METADATA_BUSINESS_ID,
    METADATA_COURSE_ID,
    METADATA_COURSE_KEY,
    METADATA_DOCUMENT_ID,
    METADATA_DOCUMENT_IDS,
)
from configuration.error_constants import DATABASE_CACHE_CLEAR_ERROR_MESSAGE, DATABASE_CACHE_DELETE_ERROR_MESSAGE
from database.collection_setup import collection_is_ready, create_collection_if_missing, forget_collection
from database.qdrant_client_manager import client
from qdrant_client.models import FieldCondition, Filter, MatchAny, MatchValue, PointStruct

CACHE_INDEX_FIELDS = (
    METADATA_COURSE_ID,
    METADATA_COURSE_KEY,
    METADATA_DOCUMENT_ID,
    METADATA_DOCUMENT_IDS,
)


def ensure_cache_collection(business_id: str) -> str:
    """Create the business's cache collection if missing. Only for writes (saving an answer)."""
    collection_name = get_cache_collection_name(business_id)
    logger.info("Ensuring cache collection exists: %s", collection_name)
    create_collection_if_missing(collection_name, CACHE_INDEX_FIELDS)
    logger.info("Cache collection ready: %s", collection_name)
    return collection_name


def _existing_cache_collection(business_id: str) -> str | None:
    """The cache collection name if it exists, else None. Never creates it."""
    collection_name = get_cache_collection_name(business_id)

    if collection_is_ready(collection_name, CACHE_INDEX_FIELDS):
        return collection_name

    logger.info("Cache collection does not exist yet: %s", collection_name)
    return None


def search_cache(*, query_embedding: list[float], business_id: str, course_ids: list[str], limit: int = CACHE_TOP_K):
    collection_name = _existing_cache_collection(business_id)

    if collection_name is None:
        return []

    try:
        logger.info("Cache Qdrant search started. Collection=%s | courses=%s | limit=%d", collection_name, course_ids, limit)
        # Only reuse answers cached for exactly the same set of courses.
        query_filter = Filter(
            must=[
                FieldCondition(key=METADATA_COURSE_KEY, match=MatchValue(value=build_course_key(course_ids))),
            ],
        )
        result = client.query_points(
            collection_name=collection_name,
            query=query_embedding,
            query_filter=query_filter,
            limit=limit,
        )
        logger.info("Cache Qdrant search completed. Collection=%s | results=%d", collection_name, len(result.points))
        return result.points

    except Exception as ex:
        logger.exception("Cache search failed: %s", ex)
        raise DatabaseException("Unable to search cache.") from ex


def save_cache(*, question: str, embedding: list[float], context: str, answer: str, documentPayload: dict, business_id: str, course_ids: list[str], document_ids: list[str]):
    collection_name = ensure_cache_collection(business_id)

    try:
        logger.info("Cache Qdrant write started. Collection=%s | business_id=%s | courses=%s", collection_name, business_id, course_ids)
        point = PointStruct(
            id=str(uuid.uuid4()),
            vector=embedding,
            payload={
                "question": question,
                "context": context,
                "answer": answer,
                METADATA_BUSINESS_ID: business_id,
                METADATA_COURSE_ID: course_ids,
                METADATA_COURSE_KEY: build_course_key(course_ids),
                METADATA_DOCUMENT_ID: documentPayload.get(METADATA_DOCUMENT_ID),
                METADATA_DOCUMENT_IDS: document_ids,
                "source": documentPayload.get("source"),
                "page": documentPayload.get("page"),
            },
        )
        client.upsert(collection_name=collection_name, points=[point])
        logger.info("Cache Qdrant write completed successfully. Collection=%s", collection_name)

    except Exception as ex:
        logger.exception("Failed to save cache: %s", ex)
        raise DatabaseException("Unable to save cache.") from ex


def delete_cache_for_document(*, business_id: str, course_ids: list[str], document_id: str) -> bool:
    collection_name = _existing_cache_collection(business_id)

    if collection_name is None:
        return False

    try:
        logger.info("Cache deletion started. Collection=%s | document_id=%s | courses=%s", collection_name, document_id, course_ids)
        # Match answers whose top chunk came from the document (older entries)
        # or that used the document anywhere in their context.
        cache_filter = Filter(
            must=[
                FieldCondition(key=METADATA_COURSE_ID, match=MatchAny(any=course_ids)),
            ],
            should=[
                FieldCondition(key=METADATA_DOCUMENT_ID, match=MatchValue(value=document_id)),
                FieldCondition(key=METADATA_DOCUMENT_IDS, match=MatchAny(any=[document_id])),
            ],
        )
        client.delete(collection_name=collection_name, points_selector=cache_filter)
        logger.info("Cache entries deleted successfully. Document ID=%s", document_id)
        return True

    except Exception as ex:
        logger.exception("Cache deletion failed. Document ID=%s | error=%s", document_id, ex)
        raise DatabaseException(DATABASE_CACHE_DELETE_ERROR_MESSAGE) from ex


def delete_cache_for_courses(*, business_id: str, course_ids: list[str]) -> bool:
    collection_name = _existing_cache_collection(business_id)

    if collection_name is None:
        return False

    try:
        logger.info("Course cache deletion started. Collection=%s | courses=%s", collection_name, course_ids)
        cache_filter = Filter(
            must=[
                FieldCondition(key=METADATA_COURSE_ID, match=MatchAny(any=course_ids)),
            ],
        )
        client.delete(collection_name=collection_name, points_selector=cache_filter)
        logger.info("Course cache entries deleted successfully. Courses=%s", course_ids)
        return True

    except Exception as ex:
        logger.exception("Course cache deletion failed. Courses=%s | error=%s", course_ids, ex)
        raise DatabaseException(DATABASE_CACHE_DELETE_ERROR_MESSAGE) from ex


def delete_all_cache(*, business_id: str) -> bool:
    """Delete the business's entire cache collection (recreated on next use)."""
    collection_name = get_cache_collection_name(business_id)

    try:
        logger.info("Cache collection deletion started. Collection=%s", collection_name)

        if not client.collection_exists(collection_name=collection_name):
            logger.info("Cache collection does not exist; nothing deleted. Collection=%s", collection_name)
            forget_collection(collection_name)
            return False

        client.delete_collection(collection_name=collection_name)
        forget_collection(collection_name)
        logger.info("Cache collection deleted successfully. Business ID=%s", business_id)
        return True

    except Exception as ex:
        logger.exception("Full cache deletion failed. Business ID=%s | error=%s", business_id, ex)
        raise DatabaseException(DATABASE_CACHE_CLEAR_ERROR_MESSAGE) from ex
