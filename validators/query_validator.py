# ==========================================================
# Query Validation Utilities
# Validates user queries by ensuring they are not empty and
# do not exceed the maximum allowed length before processing.
# ==========================================================

from configuration.config import MAX_QUERY_LENGTH
from configuration.error_constants import (
    EMPTY_QUERY_ERROR,
    QUERY_LENGTH_ERROR,
)
from exceptions.contentkosh_exception import ContentKoshException
from exceptions.qdrant_exception import QdrantConnectionException
from exceptions.validation_exception import (
    BusinessNotFoundException,
    CourseNotFoundException,
    EmptyQueryException,
    QueryTooLongException,
)
from repositories.kb_repository import businessExists, findMissingCourseIds


def validate_query_scope(business_id: str, course_ids: list[str]) -> None:
    """
    Check that the business has a Knowledge Base and that every course ID has
    documents in it, so the caller gets a clear error instead of "Answer not found".

    Course IDs are matched exactly (case-sensitive), the same way the search does.

    Raises:
        BusinessNotFoundException
        CourseNotFoundException
        QdrantConnectionException (or the repository's own error) if Qdrant fails
    """
    cleaned_course_ids = list(dict.fromkeys(
        course_id.strip() for course_id in course_ids if course_id and course_id.strip()
    ))

    try:
        if not businessExists(business_id):
            raise BusinessNotFoundException(business_id)

        missing_course_ids = findMissingCourseIds(business_id, cleaned_course_ids)
    except ContentKoshException as exception:
        # Same errors the query itself would give if Qdrant were down.
        raise (exception.cause or QdrantConnectionException()) from exception

    if missing_course_ids:
        raise CourseNotFoundException(business_id, missing_course_ids)
def validate_query(query: str) -> None:
    """
    Validate user query.

    Raises:
        EmptyQueryException
        QueryTooLongException
    """
    if query is None or not query.strip():
        raise EmptyQueryException(
            EMPTY_QUERY_ERROR,
        )

    if len(query.strip()) > MAX_QUERY_LENGTH:
        raise QueryTooLongException(
            QUERY_LENGTH_ERROR.format(
                MAX_QUERY_LENGTH,
            )
        )