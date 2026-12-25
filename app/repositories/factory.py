"""Selects the storage backend declared by ``STORAGE_BACKEND``."""

from __future__ import annotations

import logging
from functools import lru_cache

from app.config import get_settings
from app.repositories.base import TransactionRepository

logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def get_repository() -> TransactionRepository:
    """Return the process-wide repository instance for the configured backend.

    Both backends are imported lazily and symmetrically. This is load-bearing,
    not a style choice: the AWS Lambda package ships boto3 but not SQLAlchemy,
    so an eager SQL import would crash the function on cold start. The reverse
    holds locally, where boto3 credentials need not be resolvable.
    """
    backend = get_settings().storage_backend

    if backend == "dynamodb":
        from app.repositories.dynamo_repository import DynamoTransactionRepository

        logger.info("Using DynamoDB storage backend")
        return DynamoTransactionRepository()

    from app.repositories.sql_repository import SqlTransactionRepository

    logger.info("Using PostgreSQL storage backend")
    return SqlTransactionRepository()


def reset_repository_cache() -> None:
    """Clear the cached repository. Used by tests that switch backends."""
    get_repository.cache_clear()
