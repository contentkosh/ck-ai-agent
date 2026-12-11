# ==========================================================
# GENERIC ERROR MESSAGES
# ==========================================================

DATABASE_ERROR_MESSAGE = "Database operation failed."
PDF_PROCESSING_ERROR_MESSAGE = "Unable to process PDF."
EMBEDDING_ERROR_MESSAGE = "Embedding generation failed."
VALIDATION_ERROR_MESSAGE = "Validation failed."
RESOURCE_NOT_FOUND_MESSAGE = "Resource not found."
INTERNAL_SERVER_ERROR_MESSAGE = "Internal Server Error"

# ==========================================================
# DOCUMENT ERROR MESSAGES
# ==========================================================

DOCUMENT_PROCESSING_ERROR_MESSAGE = "Document processing failed."
DOCUMENT_NOT_FOUND_MESSAGE = "Document not found."
INVALID_DOCUMENT_MESSAGE = "Invalid document."
EMPTY_DOCUMENT_MESSAGE = "Document is empty."
DUPLICATE_DOCUMENT_MESSAGE = "'{}' has already been uploaded for this business and course."

# ==========================================================
# LLM ERROR MESSAGES
# ==========================================================

LLM_RESPONSE_ERROR_MESSAGE = "LLM response generation failed."
LLM_TIMEOUT_ERROR_MESSAGE = "LLM request timed out."

# ==========================================================
# QDRANT ERROR MESSAGES
# ==========================================================

QDRANT_CONNECTION_ERROR_MESSAGE = "Unable to connect to Qdrant."
QDRANT_INSERT_ERROR_MESSAGE = "Failed to insert vectors into Qdrant."
QDRANT_SEARCH_ERROR_MESSAGE = "Failed to search Qdrant."
QDRANT_FETCH_ERROR_MESSAGE = "Failed to fetch Knowledge Base records."
QDRANT_DELETE_ERROR_MESSAGE = "Failed to delete Knowledge Base records."

# ==========================================================
# VALIDATION ERROR MESSAGES
# ==========================================================

INVALID_FILE_ERROR_MESSAGE = "Invalid file uploaded."
EMPTY_FILE_ERROR_MESSAGE = "Uploaded file is empty."
INVALID_REQUEST_ERROR_MESSAGE = "Invalid request."

# ==========================================================
# DATABASE ERROR MESSAGES
# ==========================================================

DATABASE_INSERT_ERROR_MESSAGE = "Unable to insert vectors."
DATABASE_SEARCH_ERROR_MESSAGE = "Semantic search failed."
DATABASE_FETCH_ERROR_MESSAGE = "Unable to fetch records."
DATABASE_FETCH_DOCUMENTS_ERROR_MESSAGE = "Unable to fetch uploaded documents."
DATABASE_DELETE_ERROR_MESSAGE = "Unable to delete document."
DATABASE_CLEAR_ERROR_MESSAGE = "Unable to clear Knowledge Base."

# ==========================================================
# KNOWLEDGE BASE INGESTION ERRORS
# ==========================================================

EMBEDDING_GENERATION_FAILED_MESSAGE = "Failed to generate embedding."
PDF_READ_FAILED_MESSAGE = "Unable to process '{}'."
DOCUMENT_PROCESSING_FAILED_MESSAGE = "Failed to process '{}'."
KNOWLEDGE_BASE_INGESTION_FAILED_MESSAGE = "Knowledge Base ingestion failed."
EMPTY_DOCUMENT_TEXT_MESSAGE = "The uploaded PDF contains no readable text."

# ==========================================================
# QUERY ERROR MESSAGES
# ==========================================================

EMPTY_QUERY_ERROR = "Query cannot be empty."
QUERY_LENGTH_ERROR = "Query cannot exceed {} characters."
ANSWER_NOT_FOUND_MESSAGE = "Answer not found in the Knowledge Base."
CHAT_SERVICE_ERROR_MESSAGE = "Unable to process user query."
BUSINESS_NOT_FOUND_ERROR = "Business '{}' does not exist. Upload documents for it first."
COURSE_NOT_FOUND_ERROR = "Course ID(s) {} do not exist in business '{}'."

# ==========================================================
# FILE VALIDATION ERRORS
# ==========================================================

NO_FILENAME_ERROR = "Uploaded file has no filename."
INVALID_FILE_TYPE_ERROR = "Invalid file type. Only PDF files are allowed."
EMPTY_UPLOADED_FILE_ERROR = "Uploaded file is empty."
INVALID_PDF_SIGNATURE_ERROR = "File content does not match a valid PDF."
FILE_SIZE_EXCEEDED_ERROR = "File size exceeds the maximum allowed limit of {} MB."
UPLOADED_FILE_NOT_FOUND_ERROR = "Uploaded file could not be found."
NO_READABLE_TEXT_MESSAGE = "The uploaded PDF does not contain any readable text."

# ==========================================================
# UPLOAD VALIDATION ERRORS
# ==========================================================

NO_FILES_UPLOADED_ERROR = "No files were uploaded."

# ==========================================================
# API ERROR RESPONSES
# ==========================================================

UPLOAD_FAILED = "Document upload failed."
INVALID_FILE = "Only PDF files are allowed."

# ==========================================================
# COLLECTION SCRIPT ERRORS
# ==========================================================

DOCUMENT_NOT_FOUND_ERROR = "Document '{}' does not exist."
KNOWLEDGE_BASE_ERROR_MESSAGE = "Knowledge Base operation failed."

# ==========================================================
# CACHE ERRORS
# ==========================================================

CACHE_DOCUMENT_INVALIDATION_FAILED_LOG = "Failed to invalidate cache for document %s: %s"
CACHE_CLEAR_FAILED_LOG = "Failed to clear cache for business %s: %s"
DATABASE_CACHE_DELETE_ERROR_MESSAGE = "Unable to delete document cache."
DATABASE_CACHE_CLEAR_ERROR_MESSAGE = "Unable to clear cache."