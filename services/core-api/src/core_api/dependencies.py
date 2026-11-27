"""FastAPI dependencies for the Core API.

Provides:
  - Database session (get_db)
  - Request context (request_id, correlation_id headers)
  - Idempotency key extraction

Task 3.5: Request IDs and correlation IDs on every request.
Task 3.4: Authentication dependency imported from auth.py.
"""

from __future__ import annotations

import uuid
from typing import Annotated, AsyncGenerator

from fastapi import Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from shared.db.session import create_session_factory


async def get_db(request: Request) -> AsyncGenerator[AsyncSession, None]:
    """Yield an async database session from the app-level session factory.

    The factory is created during lifespan startup in main.py and stored
    on app.state.session_factory.
    """
    async with request.app.state.session_factory() as session:
        try:
            yield session
            await session.commit()
        except Exception:
            await session.rollback()
            raise


def get_request_id(
    x_request_id: Annotated[str | None, Header(alias="X-Request-ID")] = None,
) -> str:
    """Return the caller-supplied request ID or generate one.

    task 3.5, architecture-design.md §4.1.
    """
    return x_request_id or str(uuid.uuid4())


def get_correlation_id(
    x_correlation_id: Annotated[str | None, Header(alias="X-Correlation-ID")] = None,
) -> str:
    """Return the caller-supplied correlation ID or generate one.

    task 3.5, architecture-design.md §4.1, R1 AC5.
    """
    return x_correlation_id or str(uuid.uuid4())


def get_idempotency_key(
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> str | None:
    """Extract the optional idempotency key from the request header.

    architecture-design.md §4.1: 'Apply idempotency keys to operations
    that may be retried.'
    R13 AC4: idempotency controls to prevent duplicate operations.
    """
    return idempotency_key
