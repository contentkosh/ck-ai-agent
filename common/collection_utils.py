import re

from configuration.constants import BUSINESS_ID_NORMALIZATION_PATTERN


def normalize_id(value: str) -> str:
    """
    Normalize an ID so it can safely be used
    in collection names and metadata.
    """
    normalized_value = re.sub(
        BUSINESS_ID_NORMALIZATION_PATTERN,
        "_",
        value.strip().lower(),
    )
    normalized_value = normalized_value.strip("_")

    if not normalized_value:
        raise ValueError("ID must contain at least one valid character.")

    return normalized_value


def build_course_key(course_ids: list[str]) -> str:
    """
    Return an order-independent key for an exact set of course IDs.
    """
    return ",".join(sorted(set(course_ids)))


def get_kb_collection_name(business_id: str) -> str:
    """
    Return the Knowledge Base collection name: the normalized business ID itself,
    for example "1" or "mukund".

    Each chunk has a dense bge-m3 vector (1024) and a BM25 sparse vector. If the
    embedding model changes, collection_setup rejects the old collection because
    the vector size no longer matches.
    """
    return normalize_id(business_id)


def get_cache_collection_name(business_id: str) -> str:
    """
    Return the semantic cache collection name: "{business_id}_cache",
    for example "1_cache".
    """
    return f"{normalize_id(business_id)}_cache"
