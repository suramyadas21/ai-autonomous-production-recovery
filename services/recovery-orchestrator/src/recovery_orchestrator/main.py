"""Recovery Orchestrator entry point.

The service exposes authenticated investigation and patch-proposal workflow
entry points. Workflow-wide retries and state management remain Orchestrator
responsibilities.
"""

import uuid

from fastapi import FastAPI
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import Response

from recovery_orchestrator.investigation_router import router as investigation_router
from recovery_orchestrator.patch_generation_router import router as patch_router

app = FastAPI(
    title="Recovery Orchestrator",
    description="Workflow state machine, policy engine, recovery verification",
    version="0.1.0",
)


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Propagate request and correlation identifiers across service calls."""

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
app.include_router(investigation_router)
app.include_router(patch_router)


@app.get("/api/v1/health")
async def health() -> dict[str, str]:
    """Liveness check."""
    return {"status": "healthy", "service": "recovery-orchestrator"}


@app.get("/api/v1/ready")
async def ready() -> dict[str, str]:
    """Readiness check — will check DB dependency in later tasks."""
    return {"status": "ready", "service": "recovery-orchestrator"}
