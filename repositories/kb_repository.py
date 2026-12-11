from typing import Optional

from httpx import ConnectError
from qdrant_client.http.exceptions import ResponseHandlingException
from qdrant_client.models import (
    FieldCondition,
    Filter,
    Fusion,
    FusionQuery,
    MatchAny,
    MatchValue,
    Prefetch,
)

from common.collection_utils import get_kb_collection_name
from common.logger import logger
from common.sparse_embedding_client import get_sparse_model
from configuration.config import (
    HYBRID_SEARCH_ENABLED,
    SCROLL_LIMIT,
    SEARCH_LIMIT,
    SEARCH_SCORE_THRESHOLD,
)
from configuration.constants import (
    CLEAR_KB_FAILED_LOG,
    CLEAR_KB_LOG,
    DELETE_DOCUMENT_FAILED_LOG,
    DELETE_DOCUMENT_LOG,
    DENSE_VECTOR_NAME,
    DOCUMENT_NOT_FOUND_LOG,
    FETCH_DOCUMENTS_FAILED_LOG,
    FETCH_DOCUMENTS_LOG,
    METADATA_COURSE_ID,
    METADATA_DOCUMENT_ID,
    METADATA_SOURCE,
    SPARSE_VECTOR_NAME,
    SEMANTIC_SEARCH_FAILED_LOG,
    SEMANTIC_SEARCH_LOG,
    VECTOR_INSERTION_FAILED_LOG,
    VECTOR_INSERTION_LOG,
)
from configuration.error_constants import (
    DATABASE_CLEAR_ERROR_MESSAGE,
    DATABASE_DELETE_ERROR_MESSAGE,
    DATABASE_FETCH_ERROR_MESSAGE,
    DATABASE_INSERT_ERROR_MESSAGE,
    DATABASE_SEARCH_ERROR_MESSAGE,
)
from database.collection_setup import (
    collection_is_ready,
    create_collection_if_missing,
    forget_collection,
)
from database.qdrant_client_manager import client
from dto.file_response_dto import UploadedDocumentDto
from exceptions.contentkosh_exception import ContentKoshException
from exceptions.qdrant_exception import (
    QdrantConnectionException,
    QdrantDeleteException,
    QdrantFetchException,
    QdrantInsertException,
    QdrantSearchException,
)


def _scrollRecords(
    collectionName: str,
    queryFilter: Optional[Filter] = None,
    withPayload: bool | list[str] = True,
) -> list:
    allRecords: list = []
    nextOffset = None
    pageCount = 0
    logger.info("Qdrant scroll started. Collection=%s", collectionName)

    while True:
        records, nextOffset = client.scroll(
            collection_name=collectionName,
            scroll_filter=queryFilter,
            limit=SCROLL_LIMIT,
            offset=nextOffset,
            with_payload=withPayload,
        )
        allRecords.extend(records)
        pageCount += 1

        if nextOffset is None:
            break

    logger.info(
        "Qdrant scroll completed. Collection=%s | records=%d | pages=%d",
        collectionName,
        len(allRecords),
        pageCount,
    )
    return allRecords


KB_INDEX_FIELDS = (METADATA_COURSE_ID, METADATA_DOCUMENT_ID, METADATA_SOURCE)


def ensureCollection(businessId: str) -> str:
    """Create the business's collection if missing. Only for writes (saving chunks)."""
    collectionName = get_kb_collection_name(businessId)
    logger.info("Ensuring Knowledge Base collection exists: %s", collectionName)
    create_collection_if_missing(collectionName, KB_INDEX_FIELDS, hybrid=True)
    logger.info("Knowledge Base collection ready: %s", collectionName)
    return collectionName


def _existingCollection(businessId: str) -> str | None:
    """The business's collection name if it exists, else None. Never creates it,
    so reads and deletes for a business with no uploads leave Qdrant untouched."""
    collectionName = get_kb_collection_name(businessId)

    if collection_is_ready(collectionName, KB_INDEX_FIELDS, hybrid=True):
        return collectionName

    logger.info("Knowledge Base collection does not exist yet: %s", collectionName)
    return None


def businessExists(businessId: str) -> bool:
    """True if the business has a Knowledge Base collection (something was uploaded)."""
    return _existingCollection(businessId) is not None


def findMissingCourseIds(businessId: str, courseIds: list[str]) -> list[str]:
    """Course IDs with no chunk in the business's collection (exact, case-sensitive match).
    Every course ID counts as missing if the collection doesn't exist."""
    collectionName = _existingCollection(businessId)

    if collectionName is None:
        return list(courseIds)

    try:
        missing = []

        for courseId in courseIds:
            existing, _ = client.scroll(
                collection_name=collectionName,
                scroll_filter=Filter(
                    must=[FieldCondition(key=METADATA_COURSE_ID, match=MatchValue(value=courseId))]
                ),
                limit=1,
                with_payload=False,
            )

            if not existing:
                missing.append(courseId)

        logger.info(
            "Course ID check completed. Collection=%s | courses=%s | missing=%s",
            collectionName,
            courseIds,
            missing,
        )
        return missing

    except Exception as ex:
        logger.exception("Course ID check failed. Collection=%s | error=%s", collectionName, ex)

        if isQdrantConnectionError(ex):
            raise ContentKoshException(
                DATABASE_FETCH_ERROR_MESSAGE, cause=QdrantConnectionException()
            ) from ex

        raise ContentKoshException(
            DATABASE_FETCH_ERROR_MESSAGE, cause=QdrantFetchException()
        ) from ex


def buildUploadedDocument(payload: dict) -> UploadedDocumentDto:
    return UploadedDocumentDto(
        document_id=payload.get(METADATA_DOCUMENT_ID),
        source=payload.get(METADATA_SOURCE),
    )


def isQdrantConnectionError(exception: Exception) -> bool:
    return isinstance(exception, ResponseHandlingException) and isinstance(
        getattr(exception, "source", None), ConnectError
    )


def saveChunks(points: list, businessId: str) -> None:
    collectionName = ensureCollection(businessId)

    try:
        logger.info(
            "Qdrant vector insertion started. Collection=%s | points=%d",
            collectionName,
            len(points),
        )
        client.upsert(collection_name=collectionName, points=points)
        logger.info(VECTOR_INSERTION_LOG, len(points))

    except Exception as exception:
        logger.exception(VECTOR_INSERTION_FAILED_LOG, exception)

        if isQdrantConnectionError(exception):
            raise ContentKoshException(
                DATABASE_INSERT_ERROR_MESSAGE, cause=QdrantConnectionException()
            ) from exception

        raise ContentKoshException(
            DATABASE_INSERT_ERROR_MESSAGE, cause=QdrantInsertException()
        ) from exception


def _buildMetadataFilter(courseIds: Optional[list[str]] = None) -> Optional[Filter]:
    if not courseIds:
        return None

    return Filter(
        must=[FieldCondition(key=METADATA_COURSE_ID, match=MatchAny(any=courseIds))]
    )


def searchChunks(
    queryEmbedding: list[float],
    businessId: str,
    courseIds: list[str],
    *,
    queryText: str,
    limit: int = SEARCH_LIMIT,
    scoreThreshold: Optional[float] = SEARCH_SCORE_THRESHOLD,
):
    """
    Find the chunks most relevant to the question.

    Hybrid (HYBRID_SEARCH_ENABLED): dense and BM25 searches run side by side and are
    fused with Reciprocal Rank Fusion. scoreThreshold (cosine) applies to the dense
    side only, and the returned scores are RRF scores, not cosine similarities.

    Dense only: a plain cosine search, scores are cosine similarities.
    """
    collectionName = _existingCollection(businessId)

    if collectionName is None:
        return []

    try:
        logger.info(
            "Qdrant search started. Collection=%s | hybrid=%s | courses=%s | limit=%d | dense_score_threshold=%s",
            collectionName,
            HYBRID_SEARCH_ENABLED,
            courseIds,
            limit,
            scoreThreshold,
        )
        queryFilter = _buildMetadataFilter(courseIds=courseIds)

        if HYBRID_SEARCH_ENABLED:
            searchResult = client.query_points(
                collection_name=collectionName,
                prefetch=[
                    Prefetch(
                        query=queryEmbedding,
                        using=DENSE_VECTOR_NAME,
                        filter=queryFilter,
                        limit=limit,
                        score_threshold=scoreThreshold,
                    ),
                    Prefetch(
                        query=get_sparse_model().embed_query(queryText),
                        using=SPARSE_VECTOR_NAME,
                        filter=queryFilter,
                        limit=limit,
                    ),
                ],
                query=FusionQuery(fusion=Fusion.RRF),
                limit=limit,
            )
        else:
            searchResult = client.query_points(
                collection_name=collectionName,
                query=queryEmbedding,
                using=DENSE_VECTOR_NAME,
                query_filter=queryFilter,
                limit=limit,
                score_threshold=scoreThreshold,
            )

        logger.info("%s: %s", SEMANTIC_SEARCH_LOG, len(searchResult.points))

        if searchResult.points:
            logger.info(
                "Qdrant semantic search scores: %s",
                [round(point.score, 4) for point in searchResult.points],
            )

        return searchResult.points

    except Exception as ex:
        logger.exception("%s: %s", SEMANTIC_SEARCH_FAILED_LOG, ex)

        if isQdrantConnectionError(ex):
            raise ContentKoshException(
                DATABASE_SEARCH_ERROR_MESSAGE, cause=QdrantConnectionException()
            ) from ex

        raise ContentKoshException(
            DATABASE_SEARCH_ERROR_MESSAGE, cause=QdrantSearchException()
        ) from ex


def getUploadedFiles(
    businessId: str,
    courseIds: list[str],
) -> list[UploadedDocumentDto]:
    collectionName = _existingCollection(businessId)

    if collectionName is None:
        return []

    try:
        logger.info(
            "Fetching uploaded documents. Collection=%s | courses=%s",
            collectionName,
            courseIds,
        )
        courseFilter = _buildMetadataFilter(courseIds=courseIds)
        # Only the fields needed to list documents, not every chunk's text.
        records = _scrollRecords(
            collectionName,
            courseFilter,
            withPayload=[METADATA_DOCUMENT_ID, METADATA_SOURCE],
        )
        documents: dict[str, UploadedDocumentDto] = {}

        for point in records:
            payload = point.payload or {}
            documentId = payload.get(METADATA_DOCUMENT_ID)

            if not documentId:
                continue

            if documentId not in documents:
                documents[documentId] = buildUploadedDocument(payload)

        logger.info("%s: %s", FETCH_DOCUMENTS_LOG, len(documents))
        return list(documents.values())

    except Exception as ex:
        logger.exception("%s: %s", FETCH_DOCUMENTS_FAILED_LOG, ex)

        if isQdrantConnectionError(ex):
            raise ContentKoshException(
                DATABASE_FETCH_ERROR_MESSAGE, cause=QdrantConnectionException()
            ) from ex

        raise ContentKoshException(
            DATABASE_FETCH_ERROR_MESSAGE, cause=QdrantFetchException()
        ) from ex


def documentExistsForCourses(
    *, businessId: str, filename: str, courseIds: list[str]
) -> bool:
    """Return True if a document with this exact filename already exists
    in the business collection for any of the given course IDs."""
    collectionName = _existingCollection(businessId)

    if collectionName is None:
        return False

    try:
        logger.info(
            "Duplicate document check started. Collection=%s | file=%s | courses=%s",
            collectionName,
            filename,
            courseIds,
        )
        duplicateFilter = Filter(
            must=[
                FieldCondition(key=METADATA_SOURCE, match=MatchValue(value=filename)),
                FieldCondition(key=METADATA_COURSE_ID, match=MatchAny(any=courseIds)),
            ]
        )

        existing, _ = client.scroll(
            collection_name=collectionName,
            scroll_filter=duplicateFilter,
            limit=1,
            with_payload=False,
        )

        exists = bool(existing)
        logger.info(
            "Duplicate document check completed. file=%s | exists=%s",
            filename,
            exists,
        )
        return exists

    except Exception as ex:
        logger.exception(
            "Duplicate document check failed. file=%s | error=%s", filename, ex
        )

        if isQdrantConnectionError(ex):
            raise ContentKoshException(
                DATABASE_FETCH_ERROR_MESSAGE, cause=QdrantConnectionException()
            ) from ex

        raise ContentKoshException(
            DATABASE_FETCH_ERROR_MESSAGE, cause=QdrantFetchException()
        ) from ex


def getCourseIdsForDocument(*, documentId: str, businessId: str) -> list[str] | None:
    collectionName = _existingCollection(businessId)

    if collectionName is None:
        return None

    try:
        logger.info(
            "Retrieving course IDs for document. Collection=%s | document_id=%s",
            collectionName,
            documentId,
        )
        documentFilter = Filter(
            must=[
                FieldCondition(
                    key=METADATA_DOCUMENT_ID, match=MatchValue(value=documentId)
                )
            ]
        )

        existing, _ = client.scroll(
            collection_name=collectionName,
            scroll_filter=documentFilter,
            limit=1,
            with_payload=True,
        )

        if not existing:
            logger.info("No Knowledge Base record found for document: %s", documentId)
            return None

        payload = existing[0].payload or {}
        courseIds = payload.get(METADATA_COURSE_ID)

        if isinstance(courseIds, list):
            logger.info(
                "Course IDs retrieved for document %s: %s", documentId, courseIds
            )
            return courseIds

        if courseIds is not None:
            logger.info(
                "Single course ID retrieved for document %s: %s", documentId, courseIds
            )
            return [courseIds]

        logger.info("Document %s has no course IDs.", documentId)
        return None

    except Exception as ex:
        logger.exception(
            "Failed to retrieve course IDs for document %s: %s", documentId, ex
        )

        if isQdrantConnectionError(ex):
            raise ContentKoshException(
                DATABASE_DELETE_ERROR_MESSAGE, cause=QdrantConnectionException()
            ) from ex

        raise ContentKoshException(
            DATABASE_DELETE_ERROR_MESSAGE, cause=QdrantDeleteException()
        ) from ex


def deleteDocument(documentId: str, businessId: str) -> bool:
    collectionName = _existingCollection(businessId)

    if collectionName is None:
        return False

    try:
        logger.info(
            "Document deletion started. Collection=%s | document_id=%s",
            collectionName,
            documentId,
        )
        documentFilter = Filter(
            must=[
                FieldCondition(
                    key=METADATA_DOCUMENT_ID, match=MatchValue(value=documentId)
                )
            ]
        )

        existing, _ = client.scroll(
            collection_name=collectionName,
            scroll_filter=documentFilter,
            limit=1,
            with_payload=False,
        )

        if not existing:
            logger.info("%s: %s", DOCUMENT_NOT_FOUND_LOG, documentId)
            return False

        client.delete(collection_name=collectionName, points_selector=documentFilter)
        logger.info("%s: %s", DELETE_DOCUMENT_LOG, documentId)
        return True

    except Exception as ex:
        logger.exception("%s: %s", DELETE_DOCUMENT_FAILED_LOG, ex)

        if isQdrantConnectionError(ex):
            raise ContentKoshException(
                DATABASE_DELETE_ERROR_MESSAGE, cause=QdrantConnectionException()
            ) from ex

        raise ContentKoshException(
            DATABASE_DELETE_ERROR_MESSAGE, cause=QdrantDeleteException()
        ) from ex


def deleteAllDocuments(businessId: str) -> bool:
    """Delete the business's entire Knowledge Base collection.

    Returns False if the collection did not exist. The collection is
    recreated automatically on the next upload.
    """
    collectionName = get_kb_collection_name(businessId)

    try:
        logger.info("Knowledge Base collection deletion started. Collection=%s", collectionName)

        if not client.collection_exists(collection_name=collectionName):
            logger.info("Knowledge Base collection does not exist; nothing deleted. Collection=%s", collectionName)
            forget_collection(collectionName)
            return False

        client.delete_collection(collection_name=collectionName)
        forget_collection(collectionName)
        logger.info(CLEAR_KB_LOG)
        logger.info("Knowledge Base collection deleted. Collection=%s", collectionName)
        return True

    except Exception as exception:
        logger.exception("%s: %s", CLEAR_KB_FAILED_LOG, exception)

        if isQdrantConnectionError(exception):
            raise ContentKoshException(
                DATABASE_CLEAR_ERROR_MESSAGE, cause=QdrantConnectionException()
            ) from exception

        raise ContentKoshException(
            DATABASE_CLEAR_ERROR_MESSAGE,
            cause=QdrantDeleteException(DATABASE_CLEAR_ERROR_MESSAGE),
        ) from exception
