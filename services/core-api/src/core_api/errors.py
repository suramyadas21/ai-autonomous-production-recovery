"""Exception handlers and error response utilities for the Core API.

Task 3.6: Standard API error responses.
architecture-design.md §4.9: error.code, error.message, request_id,
correlation_id. Never exposes secrets, credentials, or stack traces.
"""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

logger = logging.getLogger(__name__)


def _error_response(
    code: str,
    message: str,
    request_id: str,
    correlation_id: str,
    http_status: int,
) -> JSONResponse:
    """Build a standard error JSON response.

    architecture-design.md §4.9.
    """
    return JSONResponse(
        status_code=http_status,
        content={
            "error": {"code": code, "message": message},
            "request_id": request_id,
            "correlation_id": correlation_id,
        },
    )


def _ids(request: Request) -> tuple[str, str]:
    """Extract request and correlation IDs from request state (set by middleware)."""
    return (
        getattr(request.state, "request_id", "unknown"),
        getattr(request.state, "correlation_id", "unknown"),
    )


def register_exception_handlers(app: FastAPI) -> None:
    """Attach all exception handlers to the FastAPI application."""

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(
        request: Request, exc: RequestValidationError
    ) -> JSONResponse:
        """Return 422 with VALIDATION_ERROR code for malformed requests.

        R1 AC3: invalid requests return a structured error response.
        Error messages must not expose internal details.
        """
        req_id, corr_id = _ids(request)
        # Build a safe summary: field paths and messages only, no values.
        details = "; ".join(
            f"{'.'.join(str(loc) for loc in e['loc'])}: {e['msg']}"
            for e in exc.errors()
        )
        logger.warning(
            "Request validation error request_id=%s correlation_id=%s details=%s",
            req_id, corr_id, details,
        )
        return _error_response(
            code="VALIDATION_ERROR",
            message=f"Request validation failed: {details}",
            request_id=req_id,
            correlation_id=corr_id,
            http_status=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    @app.exception_handler(HTTPException)
    async def http_exception_handler(
        request: Request, exc: HTTPException
    ) -> JSONResponse:
        """Return structured error for all raised HTTPExceptions."""
        req_id, corr_id = _ids(request)
        code_map = {
            401: "UNAUTHORIZED",
            403: "FORBIDDEN",
            404: "NOT_FOUND",
            409: "CONFLICT",
            422: "VALIDATION_ERROR",
        }
        code = code_map.get(exc.status_code, "ERROR")
        return _error_response(
            code=code,
            message=exc.detail if isinstance(exc.detail, str) else str(exc.detail),
            request_id=req_id,
            correlation_id=corr_id,
            http_status=exc.status_code,
        )

    @app.exception_handler(Exception)
    async def unhandled_exception_handler(
        request: Request, exc: Exception
    ) -> JSONResponse:
        """Return 500 without exposing internal details.

        architecture-design.md §4.9: never expose stack traces.
        """
        req_id, corr_id = _ids(request)
        logger.error(
            "Unhandled exception request_id=%s correlation_id=%s",
            req_id, corr_id, exc_info=exc,
        )
        return _error_response(
            code="INTERNAL_ERROR",
            message="An internal error occurred. Check server logs for details.",
            request_id=req_id,
            correlation_id=corr_id,
            http_status=status.HTTP_500_INTERNAL_SERVER_ERROR,
        )
