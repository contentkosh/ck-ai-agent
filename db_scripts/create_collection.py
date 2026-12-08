"""
Create a business's Knowledge Base collection (hybrid: dense + BM25) if it doesn't exist.

The API creates collections automatically on first use; this script is only for manual setup.

Usage (from the project root):
    python db_scripts/create_collection.py <business_id>
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from common.collection_utils import get_kb_collection_name  # noqa: E402
from common.logger import logger  # noqa: E402
from repositories.kb_repository import ensureCollection  # noqa: E402


def main() -> None:
    if len(sys.argv) != 2:
        print(__doc__)
        sys.exit(1)

    business_id = sys.argv[1]
    ensureCollection(business_id)
    logger.info("Knowledge Base collection ready: %s", get_kb_collection_name(business_id))


if __name__ == "__main__":
    main()
