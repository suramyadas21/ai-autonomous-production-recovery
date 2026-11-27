"""Standard error handlers for the AI Investigation Service."""

from __future__ import annotations

import logging

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


logger = logging.getLogger(__name__)


def _ids(request: Request) -> tuple[str, str]:
    return (
        getattr(request.state, "request_id", "unknown"),
        getattr(request.state, "correlation_id", "unknown"),
    )


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError):
        request_id, correlation_id = _ids(request)
        message = "; ".join(
            f"{'.'.join(str(part) for part in error['loc'])}: {error['msg']}"
            for error in exc.errors()
        )
        return JSONResponse(
            status_code=422,
            content={
                "error": {"code": "VALIDATION_ERROR", "message": f"Request validation failed: {message}"},
                "request_id": request_id,
                "correlation_id": correlation_id,
            },
        )

    @app.exception_handler(HTTPException)
    async def http_handler(request: Request, exc: HTTPException):
        request_id, correlation_id = _ids(request)
        code_map = {401: "UNAUTHORIZED", 403: "FORBIDDEN", 404: "NOT_FOUND", 409: "CONFLICT", 422: "VALIDATION_ERROR"}
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "error": {"code": code_map.get(exc.status_code, "ERROR"), "message": str(exc.detail)},
                "request_id": request_id,
                "correlation_id": correlation_id,
            },
        )

    @app.exception_handler(Exception)
    async def internal_handler(request: Request, exc: Exception):
        request_id, correlation_id = _ids(request)
        logger.error(
            "Investigation request failed request_id=%s correlation_id=%s",
            request_id,
            correlation_id,
        )
        return JSONResponse(
            status_code=500,
            content={
                "error": {"code": "INTERNAL_ERROR", "message": "An internal error occurred"},
                "request_id": request_id,
                "correlation_id": correlation_id,
            },
        )
