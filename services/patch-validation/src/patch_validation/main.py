"""Patch and Validation Service entry point and patch proposal API."""

import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from patch_validation.patch_generation.routers import router as patch_router
from patch_validation.validation.routers import router as validation_router
from shared.config import get_settings
from shared.db.base import Base
from shared.db.session import create_engine, create_engine_from_url, create_session_factory


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings = get_settings()
    if settings.database_url:
        engine = create_engine_from_url(settings.database_url, echo=settings.db.echo)
        import core_api.db.models  # noqa: F401
        import ai_investigation.db.models  # noqa: F401
        import patch_validation.db.models  # noqa: F401
        import recovery_orchestrator.db.models  # noqa: F401

        async with engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
    else:
        engine = create_engine(settings.db)
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    yield
    await engine.dispose()

app = FastAPI(
    title="Patch and Validation Service",
    description="AI patch generation, independent validation, isolated testing",
    version="0.1.0",
    lifespan=lifespan,
)


class RequestContextMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())
        correlation_id = request.headers.get("X-Correlation-ID") or str(uuid.uuid4())
        request.state.request_id = request_id
        request.state.correlation_id = correlation_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Correlation-ID"] = correlation_id
        return response


app.add_middleware(RequestContextMiddleware)
app.include_router(patch_router)
app.include_router(validation_router)


@app.get("/api/v1/health")
async def health() -> dict[str, str]:
    """Liveness check."""
    return {"status": "healthy", "service": "patch-validation"}


@app.get("/api/v1/ready")
async def ready() -> dict[str, str]:
    """Readiness check — will check DB dependency in later tasks."""
    return {"status": "ready", "service": "patch-validation"}
