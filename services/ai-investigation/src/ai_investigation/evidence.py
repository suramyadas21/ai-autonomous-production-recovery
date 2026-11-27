"""Evidence collection and secret redaction for AI investigation requests.

This component prepares an investigation payload from incident and evidence
data supplied by the service boundary. It does not access Core API tables
directly, preserving the approved logical data ownership.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Iterable, Protocol

from ai_investigation.schemas import InvestigationInput


_REDACTED = "[REDACTED]"

_SENSITIVE_KEYS = {
    "api_key",
    "apikey",
    "key",
    "access_token",
    "auth_token",
    "bearer_token",
    "token",
    "refresh_token",
    "id_token",
    "authorization",
    "bearer",
    "password",
    "passwd",
    "secret",
    "client_secret",
    "private_key",
    "cookie",
    "session_token",
    "database_url",
    "db_url",
    "connection_string",
    "aws_access_key_id",
    "aws_secret_access_key",
    "aws_session_token",
}

_BEARER_PATTERN = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+\-/]+=*", re.IGNORECASE)
_KEY_VALUE_PATTERN = re.compile(
    r"(?i)\b(api[_-]?key|apikey|key|access[_-]?token|auth[_-]?token|refresh[_-]?token|"
    r"id[_-]?token|token|bearer|password|passwd|"
    r"secret|client[_-]?secret|private[_-]?key|aws[_-]?access[_-]?key[_-]?id|"
    r"aws[_-]?secret[_-]?access[_-]?key|aws[_-]?session[_-]?token)"
    r"\b(\s*[=:]\s*)(\"[^\"]*\"|'[^']*'|[^,;\s\]\}]+)",
)
_CONNECTION_PATTERN = re.compile(
    r"(?i)\b([a-z][a-z0-9+.-]*://[^:/\s@]+:)([^@\s]+)(@[^\s]+)",
)
_AWS_ACCESS_KEY_PATTERN = re.compile(r"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b")
_JWT_PATTERN = re.compile(
    r"\beyJ[A-Za-z0-9_-]+\.eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\b"
)
_EMAIL_PATTERN = re.compile(r"\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b", re.IGNORECASE)
_PHONE_PATTERN = re.compile(
    r"(?<![A-Za-z0-9])(?:\+?\d{1,3}[ .-]?)?(?:\(\d{2,4}\)[ .-]?|\d{3}[ .-])"
    r"\d{3}[ .-]\d{4}(?:\s*(?:x|ext\.?)[ ]?\d{1,6})?(?!\d)",
    re.IGNORECASE,
)
_TRUNCATION_MARKER = "...[TRUNCATED]..."
_DEPTH_MARKER = "[TRUNCATED: nesting limit]"
_ITEMS_MARKER = "[TRUNCATED: evidence item limit]"
_EVIDENCE_BYTE_MARKER = "[TRUNCATED: evidence byte limit]"
_REQUIRED_TEXT_FIELDS = {
    "incident_id",
    "application_name",
    "environment",
    "error_type",
    "source",
    "error_message",
}


@dataclass(frozen=True)
class SanitizationLimits:
    """Configurable bounds for provider-bound investigation inputs."""

    max_input_bytes: int = 65536
    max_text_chars: int = 8192
    max_evidence_items: int = 50
    max_nesting_depth: int = 8


class IncidentDetails(Protocol):
    incident_id: Any
    application_name: str
    environment: str
    error_type: str
    error_message: str
    source: str
    correlation_id: str | None


@dataclass(frozen=True)
class EvidenceItem:
    """A persisted or collected evidence item."""

    evidence_type: str
    evidence_reference: str
    evidence_metadata: dict[str, Any] | None = None


class EvidenceCollector:
    """Collect and sanitize incident evidence before provider invocation."""

    def collect(
        self,
        incident: IncidentDetails,
        evidence_items: Iterable[EvidenceItem] = (),
        *,
        inline_evidence: dict[str, Any] | None = None,
        source_revision: str | None = None,
        limits: SanitizationLimits | None = None,
    ) -> InvestigationInput:
        evidence: dict[str, Any] = {}

        if inline_evidence:
            evidence["inline"] = inline_evidence

        collected_items = [
            {
                "type": item.evidence_type,
                "reference": item.evidence_reference,
                "metadata": item.evidence_metadata,
            }
            for item in evidence_items
        ]
        if collected_items:
            evidence["persisted"] = collected_items

        request = InvestigationInput(
            incident_id=str(incident.incident_id),
            application_name=incident.application_name,
            environment=incident.environment,
            error_type=incident.error_type,
            error_message=incident.error_message,
            source=incident.source,
            evidence=evidence if evidence else None,
            source_revision=source_revision,
            correlation_id=getattr(incident, "correlation_id", None),
        )
        return sanitize_investigation_input(request, limits=limits)


class SecretRedactor:
    """Mask common sensitive values in incident evidence."""

    def redact(self, value: Any) -> Any:
        return redact_sensitive_values(value)


def redact_sensitive_values(
    value: Any,
    *,
    max_text_chars: int = 8192,
    max_nesting_depth: int = 8,
) -> Any:
    """Recursively redact common credentials and recognizable PII.

    Detection is intentionally limited to common secret patterns and common
    email/telephone forms; it is not exhaustive PII or secret discovery.
    """

    def sanitize(item: Any, depth: int) -> Any:
        if depth > max_nesting_depth:
            return _DEPTH_MARKER
        if isinstance(item, dict):
            redacted: dict[str, Any] = {}
            for key, child in item.items():
                original_key = str(key)
                normalized_key = original_key.strip().lower().replace("-", "_").replace(" ", "_")
                safe_key = _truncate_text(_redact_sensitive_text(original_key), max_text_chars)
                if normalized_key in _SENSITIVE_KEYS or _is_sensitive_key(normalized_key):
                    redacted[safe_key] = _REDACTED
                else:
                    redacted[safe_key] = sanitize(child, depth + 1)
            return redacted
        if isinstance(item, list):
            return [sanitize(child, depth + 1) for child in item]
        if isinstance(item, tuple):
            return tuple(sanitize(child, depth + 1) for child in item)
        if isinstance(item, str):
            return _truncate_text(_redact_sensitive_text(item), max_text_chars)
        return item

    return sanitize(value, 0)


def sanitize_investigation_input(
    request: InvestigationInput,
    *,
    limits: SanitizationLimits | None = None,
) -> InvestigationInput:
    """Sanitize every model-bound field and enforce a deterministic byte cap.

    Redaction occurs before truncation. Correlation IDs remain in service
    request context but are excluded from all provider inputs.
    """

    effective_limits = limits or _configured_limits()
    if effective_limits.max_input_bytes < 256:
        raise ValueError("max_input_bytes must be at least 256")
    if effective_limits.max_text_chars < len(_TRUNCATION_MARKER) + 1:
        raise ValueError("max_text_chars is too small for a visible truncation marker")
    if effective_limits.max_evidence_items < 0 or effective_limits.max_nesting_depth < 0:
        raise ValueError("evidence and nesting limits must be non-negative")

    data = request.model_dump(mode="python")
    data["correlation_id"] = None
    for field in (
        "incident_id",
        "application_name",
        "environment",
        "error_type",
        "source",
        "source_revision",
        "error_message",
    ):
        if data.get(field) is not None:
            data[field] = _truncate_text(
                _redact_sensitive_text(str(data[field])),
                effective_limits.max_text_chars,
            )

    if data.get("evidence") is not None:
        data["evidence"] = redact_sensitive_values(
            data["evidence"],
            max_text_chars=effective_limits.max_text_chars,
            max_nesting_depth=effective_limits.max_nesting_depth,
        )
        _limit_evidence_items(data["evidence"], effective_limits.max_evidence_items)

    _enforce_serialized_byte_limit(data, effective_limits)
    return InvestigationInput.model_validate(data)


def _configured_limits() -> SanitizationLimits:
    from shared.config import get_settings

    provider = get_settings().provider
    return SanitizationLimits(
        max_input_bytes=provider.investigation_max_input_bytes,
        max_text_chars=provider.investigation_max_text_chars,
        max_evidence_items=provider.investigation_max_evidence_items,
        max_nesting_depth=provider.investigation_max_nesting_depth,
    )


def _truncate_text(text: str, max_chars: int) -> str:
    if len(text) <= max_chars:
        return text
    retained = max_chars - len(_TRUNCATION_MARKER)
    left = (retained + 1) // 2
    right = retained - left
    return text[:left] + _TRUNCATION_MARKER + (text[-right:] if right else "")


def _limit_evidence_items(evidence: Any, max_items: int) -> None:
    remaining = [max_items]

    def limit_list(items: list[Any]) -> tuple[list[Any], int]:
        allowed_count = min(len(items), remaining[0])
        remaining[0] -= allowed_count
        return items[:allowed_count], len(items) - allowed_count

    def visit(value: Any) -> Any:
        if isinstance(value, dict):
            limited: dict[str, Any] = {}
            for key, child in value.items():
                if isinstance(child, list):
                    kept, omitted = limit_list(child)
                    limited[key] = [visit(item) for item in kept]
                    if omitted:
                        limited[f"{key}_omitted_items"] = {
                            "count": omitted,
                            "notice": _ITEMS_MARKER,
                        }
                else:
                    limited[key] = visit(child)
            return limited
        if isinstance(value, list):
            kept, omitted = limit_list(value)
            result = [visit(item) for item in kept]
            if omitted:
                result.append({"notice": _ITEMS_MARKER, "omitted_items": omitted})
            return result
        return value

    if isinstance(evidence, dict):
        limited = visit(evidence)
        evidence.clear()
        evidence.update(limited)


def _serialized_size(data: dict[str, Any]) -> int:
    import json

    return len(
        json.dumps(
            {key: value for key, value in data.items() if key != "correlation_id"},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    )


def _string_locations(value: Any, path: tuple[Any, ...] = ()) -> list[tuple[int, tuple[Any, ...]]]:
    locations: list[tuple[int, tuple[Any, ...]]] = []
    if isinstance(value, dict):
        for key in sorted(value):
            locations.extend(_string_locations(value[key], path + (key,)))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            locations.extend(_string_locations(child, path + (index,)))
    elif isinstance(value, str):
        if path and path[0] in _REQUIRED_TEXT_FIELDS and len(value) <= len(_TRUNCATION_MARKER):
            return locations
        locations.append((len(value.encode("utf-8")), path))
    return locations


def _get_path(data: dict[str, Any], path: tuple[Any, ...]) -> Any:
    value: Any = data
    for part in path:
        value = value[part]
    return value


def _set_path(data: dict[str, Any], path: tuple[Any, ...], value: str) -> None:
    parent: Any = data
    for part in path[:-1]:
        parent = parent[part]
    parent[path[-1]] = value


def _enforce_serialized_byte_limit(data: dict[str, Any], limits: SanitizationLimits) -> None:
    """Shrink the largest text values deterministically until JSON fits."""

    while _serialized_size(data) > limits.max_input_bytes:
        locations = _string_locations(data)
        if not locations:
            break
        size, path = max(locations, key=lambda entry: (entry[0], tuple(map(str, entry[1]))))
        current = _get_path(data, path)
        if not current:
            break
        if path and path[0] == "evidence" and len(current) <= len(_TRUNCATION_MARKER):
            if current == _TRUNCATION_MARKER:
                data["evidence"] = None
            else:
                data["evidence"] = {"notice": _EVIDENCE_BYTE_MARKER}
            continue
        new_chars = max(
            len(_TRUNCATION_MARKER),
            len(current) - max(1, (size + 1) // 2),
        )
        new_value = _truncate_text(current, new_chars)
        if new_value == current:
            if path and path[0] == "source_revision":
                data["source_revision"] = None
                continue
            if path and path[0] == "evidence":
                data["evidence"] = {"notice": _EVIDENCE_BYTE_MARKER}
                continue
            break
        _set_path(data, path, new_value)

    if _serialized_size(data) > limits.max_input_bytes:
        # Optional evidence is the first whole section removed if even empty
        # strings and structural JSON cannot fit the configured maximum.
        data["evidence"] = {"notice": _EVIDENCE_BYTE_MARKER} if data.get("evidence") else None
        for field in ("source_revision",):
            if _serialized_size(data) <= limits.max_input_bytes:
                break
            data[field] = None
    if _serialized_size(data) > limits.max_input_bytes:
        raise ValueError("Configured provider input byte limit is too small for the required incident fields")


def _is_sensitive_key(normalized_key: str) -> bool:
    return (
        normalized_key.endswith("_api_key")
        or normalized_key.endswith("_access_token")
        or normalized_key.endswith("_secret")
        or normalized_key.endswith("_password")
        or normalized_key.endswith("_private_key")
    )


def _redact_sensitive_text(text: str) -> str:
    result = text
    result = _BEARER_PATTERN.sub("Bearer " + _REDACTED, result)
    result = _CONNECTION_PATTERN.sub(
        lambda match: match.group(1) + _REDACTED + match.group(3),
        result,
    )
    result = _AWS_ACCESS_KEY_PATTERN.sub(_REDACTED, result)
    result = _JWT_PATTERN.sub(_REDACTED, result)
    result = _EMAIL_PATTERN.sub(_REDACTED, result)
    result = _PHONE_PATTERN.sub(_REDACTED, result)
    result = _KEY_VALUE_PATTERN.sub(
        lambda match: match.group(1) + match.group(2) + _REDACTED,
        result,
    )
    return result
