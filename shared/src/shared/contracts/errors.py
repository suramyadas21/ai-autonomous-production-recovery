"""Standard error response contract (design.md §4.9).

All services use this structure for error responses.
Error responses must not expose secrets, credentials, internal stack
traces, or sensitive information.
"""

from __future__ import annotations

from pydantic import BaseModel


class ErrorDetail(BaseModel):
    """Error detail within a standard error response."""

    code: str
    message: str


class ErrorResponse(BaseModel):
    """Standard error response with request and correlation IDs."""

    error: ErrorDetail
    request_id: str
    correlation_id: str
