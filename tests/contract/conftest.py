"""Contract test fixtures for the Core API.

Provides an async HTTP test client backed by an in-memory SQLite database.
No PostgreSQL or Docker required.

Task 3.7: API unit and contract tests.
"""

from __future__ import annotations

import os
import sys
from collections.abc import AsyncGenerator

import pytest
import pytest_asyncio
from httpx import ASGITransport, AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

# Ensure all src packages are importable
BASE = os.path.dirname(os.path.dirname(os.path.dirname(__file__)))
for p in [
    os.path.join(BASE, "shared", "src"),
    os.path.join(BASE, "services", "core-api", "src"),
    os.path.join(BASE, "services", "recovery-orchestrator", "src"),
    os.path.join(BASE, "services", "ai-investigation", "src"),
    os.path.join(BASE, "services", "patch-validation", "src"),
]:
    if p not in sys.path:
        sys.path.insert(0, p)

from shared.db.base import Base
import core_api.db.models  # noqa: F401 — register tables (includes IdempotencyRecord)
import ai_investigation.db.models  # noqa: F401
import patch_validation.db.models  # noqa: F401
import recovery_orchestrator.db.models  # noqa: F401

from core_api.dependencies import get_db
from core_api.main import app

# Test API keys configured as environment variables (not hardcoded secrets)
TEST_OPERATOR_KEY = "contract-test-operator-key"
TEST_ADMIN_KEY = "contract-test-admin-key"

os.environ["CORE_API_TEST_OPERATOR_KEY"] = TEST_OPERATOR_KEY
os.environ["CORE_API_TEST_ADMIN_KEY"] = TEST_ADMIN_KEY


@pytest_asyncio.fixture
async def test_db_session() -> AsyncGenerator[AsyncSession, None]:
    """In-memory SQLite session with the full schema."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


@pytest_asyncio.fixture
async def api_client(test_db_session: AsyncSession) -> AsyncGenerator[AsyncClient, None]:
    """AsyncClient wired to the Core API app with the test DB session.

    The get_db dependency is overridden to yield the test session so no
    PostgreSQL connection is required.
    """
    async def override_get_db():
        yield test_db_session

    app.dependency_overrides[get_db] = override_get_db
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        yield client
    app.dependency_overrides.clear()


OPERATOR_HEADERS = {"Authorization": f"Bearer {TEST_OPERATOR_KEY}"}
ADMIN_HEADERS = {"Authorization": f"Bearer {TEST_ADMIN_KEY}"}
