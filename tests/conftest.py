"""Pytest configuration and fixtures.

Provides async database fixtures for unit and integration tests.
Unit tests use an in-memory or mocked session; integration tests
require a real PostgreSQL connection.

See design.md §9.2, §9.3.
"""

from __future__ import annotations

import asyncio
import os
import sys
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio

# Add all service src directories to path
BASE = os.path.dirname(os.path.dirname(__file__))
for p in [
    os.path.join(BASE, "shared", "src"),
    os.path.join(BASE, "services", "core-api", "src"),
    os.path.join(BASE, "services", "recovery-orchestrator", "src"),
    os.path.join(BASE, "services", "ai-investigation", "src"),
    os.path.join(BASE, "services", "patch-validation", "src"),
    os.path.join(BASE, "services", "validation-worker", "src"),
]:
    if p not in sys.path:
        sys.path.insert(0, p)

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from shared.db.base import Base

# Import all service models so Base.metadata contains the full table graph
# before create_all is called. Without this, partial imports (e.g. only
# core_api models) leave cross-service foreign keys unresolvable in SQLite.
import core_api.db.models  # noqa: F401
import ai_investigation.db.models  # noqa: F401
import patch_validation.db.models  # noqa: F401
import recovery_orchestrator.db.models  # noqa: F401


@pytest.fixture(scope="session")
def event_loop():
    """Event loop for the test session."""
    loop = asyncio.new_event_loop()
    yield loop
    loop.close()


@pytest_asyncio.fixture
async def db_engine():
    """Create a test database engine.

    Uses SQLite for unit tests (no PostgreSQL required).
    Integration tests should override this fixture to use PostgreSQL.
    """
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield engine
    await engine.dispose()


@pytest_asyncio.fixture
async def db_session(db_engine) -> AsyncGenerator[AsyncSession, None]:
    """Create a test database session."""
    session_factory = async_sessionmaker(db_engine, class_=AsyncSession, expire_on_commit=False)
    async with session_factory() as session:
        yield session
