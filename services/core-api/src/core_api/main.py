"""Core API Service entry point.

Wires together:
  - Database lifespan (connection pool created/disposed on startup/shutdown)
  - Request context middleware (request_id, correlation_id on every request)
  - Standard exception handlers (structured error responses)
  - Versioned incident router

Task 3.1: versioned REST API endpoints under /api/v1.
Task 3.5: request IDs and correlation IDs via middleware.
Task 3.6: standard error responses via exception handlers.
Task 13.7 (R13 AC7): health and readiness endpoints include DB check.

Demo mode (DATABASE_URL env var):
  When DATABASE_URL is set to a sqlite+aiosqlite URL, the app uses SQLite
  instead of PostgreSQL. Schema is initialized via SQLAlchemy create_all()
  rather than Alembic migrations (which require psycopg and PostgreSQL).
  Production deployments must leave DATABASE_URL unset and use Alembic.
"""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from shared.config import get_settings
from shared.db.base import Base
from shared.db.session import create_engine, create_engine_from_url, create_session_factory

from core_api.errors import register_exception_handlers
from core_api.middleware.request_context import RequestContextMiddleware
from core_api.routers.incidents import router as incidents_router
from core_api.routers.workflows import router as workflows_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Create the database connection pool on startup; dispose on shutdown.

    When DATABASE_URL is set (demo/SQLite mode):
      - Creates an engine using the provided URL via create_engine_from_url().
      - Initialises the schema using Base.metadata.create_all() (ORM-based,
        database-agnostic, works with SQLite).
      - Does NOT run Alembic migrations (which require psycopg + PostgreSQL).

    When DATABASE_URL is not set (production PostgreSQL mode):
      - Creates an engine using the configured postgresql+asyncpg URL.
      - Schema management is handled by Alembic migrations run separately.

    design.md §10.6: readiness checks consider required dependencies.
    """
    settings = get_settings()

    if settings.database_url:
        # Demo / SQLite mode: use the explicit URL and initialize schema via ORM
        logger.info("DATABASE_URL is set — using demo database: %s", settings.database_url)
        engine = create_engine_from_url(settings.database_url, echo=settings.db.echo)

        # Import all models so their tables are registered with Base.metadata
        # before create_all() runs. The contract test conftest does the same.
        import core_api.db.models  # noqa: F401
        try:
            import recovery_orchestrator.db.models  # noqa: F401
            import ai_investigation.db.models  # noqa: F401
            import patch_validation.db.models  # noqa: F401
        except ImportError:
            pass  # Other services may not be on PYTHONPATH in a minimal demo setup

        async with engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
        logger.info("Demo schema initialised via create_all()")
    else:
        # Production PostgreSQL mode: use the constructed postgresql+asyncpg URL
        logger.info("No DATABASE_URL — using PostgreSQL configuration")
        engine = create_engine(settings.db)

    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    logger.info("Database engine ready for Core API")
    yield
    await engine.dispose()
    logger.info("Database engine disposed")


app = FastAPI(
    title="Core API Service",
    description="Authentication, incident management, approvals and reporting APIs",
    version="0.1.0",
    lifespan=lifespan,
)

# Request context middleware: attaches request_id and correlation_id to every
# request and echoes them in response headers. Task 3.5.
app.add_middleware(RequestContextMiddleware)

# Standard exception handlers: map validation errors, HTTP exceptions, and
# unhandled exceptions to the approved error response schema. Task 3.6.
register_exception_handlers(app)

# Incident endpoints under /api/v1. Task 3.1–3.2.
app.include_router(incidents_router)
app.include_router(workflows_router)


@app.get("/api/v1/health")
async def health() -> dict[str, str]:
    """Liveness check — service process is running."""
    return {"status": "healthy", "service": "core-api"}


@app.get("/api/v1/ready")
async def ready() -> dict[str, str | bool]:
    """Readiness check — verifies database connectivity.

    design.md §10.6: readiness shall consider required dependencies.
    R13 AC7: expose health and readiness information.
    """
    try:
        async with app.state.session_factory() as session:
            await session.execute(text("SELECT 1"))
        db_ok = True
    except Exception:
        db_ok = False

    if not db_ok:
        from fastapi.responses import JSONResponse
        from fastapi import status as http_status
        return JSONResponse(
            status_code=http_status.HTTP_503_SERVICE_UNAVAILABLE,
            content={"status": "unavailable", "service": "core-api", "database": False},
        )

    return {"status": "ready", "service": "core-api", "database": True}
