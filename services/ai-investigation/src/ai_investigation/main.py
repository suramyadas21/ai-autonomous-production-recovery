"""AI Investigation Service entry point."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI

from ai_investigation.errors import register_exception_handlers
from ai_investigation.request_context import RequestContextMiddleware
from ai_investigation.routers import router as investigations_router
from shared.config import get_settings
from shared.db.base import Base
from shared.db.session import create_engine, create_engine_from_url, create_session_factory

# Cross-service model registration (module level, not inside the lifespan).
# Investigation and InvestigationAttempt both declare ForeignKey("incidents.id"),
# which references the incidents table defined in core_api.db.models. Without
# this import, Base.metadata lacks the incidents table and SQLAlchemy raises
# NoReferencedTableError during flush. Only core_api is required — the AI
# Investigation models have no foreign keys to orchestrator or patch tables.
import core_api.db.models  # noqa: F401 — registers the incidents table
import ai_investigation.db.models  # noqa: F401 — registers own tables


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if settings.database_url:
        engine = create_engine_from_url(settings.database_url, echo=settings.db.echo)
    else:
        engine = create_engine(settings.db)

    async with engine.begin() as connection:
        if settings.database_url:
            await connection.run_sync(Base.metadata.create_all)

    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    yield
    await engine.dispose()


app = FastAPI(
    title="AI Investigation Service",
    description="Evidence analysis and root-cause recommendations",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(RequestContextMiddleware)
register_exception_handlers(app)
app.include_router(investigations_router)


@app.get("/api/v1/health")
async def health() -> dict[str, str]:
    return {"status": "healthy", "service": "ai-investigation"}


@app.get("/api/v1/ready")
async def ready() -> dict[str, str | bool]:
    try:
        async with app.state.session_factory() as session:
            from sqlalchemy import text

            await session.execute(text("SELECT 1"))
        return {"status": "ready", "service": "ai-investigation", "database": True}
    except Exception:
        return {"status": "unavailable", "service": "ai-investigation", "database": False}
