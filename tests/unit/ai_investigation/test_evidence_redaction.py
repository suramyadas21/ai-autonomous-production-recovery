"""Unit tests for evidence collection and secret redaction."""

from types import SimpleNamespace
import json

import pytest

from ai_investigation.evidence import (
    EvidenceCollector,
    EvidenceItem,
    SanitizationLimits,
    redact_sensitive_values,
    sanitize_investigation_input,
)
from ai_investigation.schemas import InvestigationInput
from ai_investigation.providers.mock import MockAIProvider
from ai_investigation.providers.openai import OpenAIProvider


class IncidentForTest:
    incident_id = "9a000000-0000-4000-8000-000000000001"
    application_name = "demo-web-app"
    environment = "local"
    error_type = "rendering_failure"
    error_message = "Dashboard failed to render; route=/dashboard"
    source = "frontend"
    correlation_id = "test-correlation"


def sensitive_payload() -> dict:
    """Synthetic test credentials; no real credentials are used."""
    return {
        "route": "/dashboard",
        "message": "TypeError at Dashboard.tsx:42",
        "api_key": "test-api-key-value",
        "authorization": "Bearer test-bearer-value",
        "password": "test-password-value",
        "database_url": "postgresql://test-user:test-db-password@db.example/testdb",
        "aws_access_key_id": "AKIATESTTESTTESTTEST",
        "aws_secret_access_key": "test-aws-secret-value",
    }


def test_redaction_preserves_diagnostic_text():
    redacted = redact_sensitive_values(sensitive_payload())

    assert redacted["route"] == "/dashboard"
    assert redacted["message"] == "TypeError at Dashboard.tsx:42"


def test_common_sensitive_keys_are_redacted():
    redacted = redact_sensitive_values(sensitive_payload())

    assert_markers_redacted(
        redacted,
        (
            "test-api-key-value",
            "test-bearer-value",
            "test-password-value",
            "test-db-password",
            "AKIATESTTESTTESTTEST",
            "test-aws-secret-value",
        ),
    )


def test_bearer_connection_string_and_embedded_key_values_are_redacted():
    text = (
        "Request failed: authorization=Bearer test-bearer-value; "
        "database=postgresql://test-user:test-db-password@db.example/testdb; "
        "api_key=test-api-key-value"
    )

    redacted = redact_sensitive_values(text)

    assert_markers_redacted(
        redacted,
        ("test-bearer-value", "test-db-password", "test-api-key-value"),
    )
    assert "Request failed" in redacted


def test_evidence_collector_gathers_incident_and_persisted_evidence():
    request = EvidenceCollector().collect(
        IncidentForTest(),
        evidence_items=[
            EvidenceItem(
                evidence_type="log",
                evidence_reference="console log",
                evidence_metadata=sensitive_payload(),
            )
        ],
        inline_evidence={"route": "/dashboard", "password": "test-password-value"},
        source_revision="test-revision",
    )

    assert request.application_name == "demo-web-app"
    assert request.source_revision == "test-revision"
    assert request.evidence is not None
    assert request.evidence["inline"]["route"] == "/dashboard"
    assert_markers_redacted(request.evidence, ("test-password-value",))
    assert request.evidence["persisted"][0]["metadata"]["message"] == "TypeError at Dashboard.tsx:42"


@pytest.mark.asyncio
async def test_mock_provider_receives_sanitized_evidence():
    provider = MockAIProvider()
    request = EvidenceCollector().collect(
        IncidentForTest(),
        inline_evidence=sensitive_payload(),
    )

    await provider.investigate(request)

    assert provider.last_sanitized_request is not None
    evidence = provider.last_sanitized_request.evidence
    assert evidence is not None
    assert evidence["inline"]["route"] == "/dashboard"
    assert evidence["inline"]["message"] == "TypeError at Dashboard.tsx:42"
    assert_markers_redacted(evidence, ("test-api-key-value",))


class FakeCompletions:
    def __init__(self):
        self.last_payload = None

    async def create(self, **kwargs):
        self.last_payload = kwargs
        message = SimpleNamespace(
            content="""{
              "probable_root_cause": "Unable to determine a definitive root cause",
              "confidence": null,
              "findings": [],
              "recommended_actions": ["Collect additional evidence"],
              "relevant_files": [],
              "potential_risks": ["Insufficient evidence"],
              "missing_information": ["Stack trace"],
              "requires_human_review": true
            }"""
        )
        return SimpleNamespace(choices=[SimpleNamespace(message=message)])


@pytest.mark.asyncio
async def test_openai_provider_receives_sanitized_evidence():
    completions = FakeCompletions()
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    provider = OpenAIProvider(
        api_key="test-only-key",
        model="test-model",
        client=client,
    )
    request = EvidenceCollector().collect(
        IncidentForTest(),
        inline_evidence=sensitive_payload(),
    )

    await provider.investigate(request)

    prompt_text = completions.last_payload["messages"][-1]["content"]
    assert_markers_redacted(
        prompt_text,
        (
            "test-api-key-value",
            "test-bearer-value",
            "test-password-value",
            "test-db-password",
            "AKIATESTTESTTESTTEST",
            "test-aws-secret-value",
        ),
    )
    assert "[REDACTED]" in prompt_text
    assert "TypeError at Dashboard.tsx:42" in prompt_text


def make_investigation_input(**updates) -> InvestigationInput:
    values = {
        "incident_id": "9a000000-0000-4000-8000-000000000001",
        "application_name": "demo-web-app",
        "environment": "local",
        "error_type": "rendering_failure",
        "error_message": "TypeError at src/view.py:42; code=E_VIEW_7",
        "source": "frontend",
        "evidence": {"message": "TypeError at src/view.py:42"},
        "source_revision": "revision-123",
        "correlation_id": "trace-context-only",
    }
    values.update(updates)
    return InvestigationInput(**values)


def assert_markers_redacted(value, markers: tuple[str, ...]) -> None:
    serialized = json.dumps(value, ensure_ascii=False, default=str)
    if any(marker in serialized for marker in markers):
        raise AssertionError("sanitized provider input retained a synthetic sensitive marker")


@pytest.mark.parametrize(
    "field_name",
    [
        "incident_id",
        "application_name",
        "environment",
        "error_type",
        "source",
        "source_revision",
        "error_message",
    ],
)
def test_every_provider_bound_text_field_is_redacted(field_name: str):
    marker = "synthetic-field-secret"
    text_value = (
        f"key={marker}"
        if field_name == "source"
        else f"diagnostic api_key={marker} path=/src/view.py:42"
    )
    request = make_investigation_input(**{field_name: text_value})

    sanitized = sanitize_investigation_input(
        request,
        limits=SanitizationLimits(),
    )

    assert_markers_redacted(sanitized.model_dump(mode="json"), (marker,))
    assert sanitized.correlation_id is None


def test_nested_evidence_keys_and_values_are_redacted():
    marker = "synthetic-nested-secret"
    request = make_investigation_input(
        evidence={
            "trace token=synthetic-key-secret": {
                "password": marker,
                "diagnostic": f"failed at src/view.py:42; token={marker}",
                "children": [{"client_secret": marker}],
            }
        }
    )

    sanitized = sanitize_investigation_input(request, limits=SanitizationLimits())

    assert_markers_redacted(
        sanitized.evidence,
        (marker, "synthetic-key-secret"),
    )


def test_email_and_phone_patterns_are_masked_but_detection_is_limited():
    redacted = redact_sensitive_values(
        "contact dev@example.test or +1 (415) 555-0137; route=/orders/42 code=E42"
    )

    if "dev@example.test" in redacted or "415) 555-0137" in redacted:
        raise AssertionError("recognizable contact marker was not masked")
    assert "route=/orders/42" in redacted
    assert "code=E42" in redacted


def test_text_limit_adds_visible_marker_and_keeps_diagnostic_edges():
    diagnostic = "ERROR_CODE_431 " + ("x" * 400) + " at /srv/app/handler.py:219"
    request = make_investigation_input(error_message=diagnostic)
    limits = SanitizationLimits(max_text_chars=96)

    sanitized = sanitize_investigation_input(request, limits=limits)

    assert len(sanitized.error_message) <= limits.max_text_chars
    assert "[TRUNCATED]" in sanitized.error_message
    assert sanitized.error_message.startswith("ERROR_CODE_431")
    assert sanitized.error_message.endswith("/srv/app/handler.py:219")


def test_evidence_item_limit_records_omitted_count():
    request = make_investigation_input(
        evidence={"persisted": [{"message": f"failure {index}"} for index in range(7)]}
    )

    sanitized = sanitize_investigation_input(
        request,
        limits=SanitizationLimits(max_evidence_items=3),
    )

    assert len(sanitized.evidence["persisted"]) == 3
    assert sanitized.evidence["persisted_omitted_items"]["count"] == 4
    assert "[TRUNCATED" in sanitized.evidence["persisted_omitted_items"]["notice"]


def test_nested_inline_evidence_arrays_obey_item_limit():
    request = make_investigation_input(
        evidence={"inline": {"events": [{"code": f"E{index}"} for index in range(5)]}}
    )

    sanitized = sanitize_investigation_input(
        request,
        limits=SanitizationLimits(max_evidence_items=2),
    )

    events = sanitized.evidence["inline"]["events"]
    assert len(events) == 2
    assert sanitized.evidence["inline"]["events_omitted_items"]["count"] == 3


def test_persisted_and_inline_arrays_share_one_item_budget():
    request = make_investigation_input(
        evidence={
            "persisted": [{"message": "persisted"} for _ in range(3)],
            "inline": {"events": [{"message": "inline"} for _ in range(3)]},
        }
    )

    sanitized = sanitize_investigation_input(
        request,
        limits=SanitizationLimits(max_evidence_items=4),
    )

    persisted_count = len(sanitized.evidence["persisted"])
    inline_count = len(sanitized.evidence["inline"]["events"])
    assert persisted_count + inline_count == 4
    assert sanitized.evidence["inline"]["events_omitted_items"]["count"] == 2


def test_nesting_limit_replaces_deep_content():
    marker = "synthetic-deep-secret"
    evidence = {"level": {"level": {"level": {"secret": marker}}}}
    sanitized = sanitize_investigation_input(
        make_investigation_input(evidence=evidence),
        limits=SanitizationLimits(max_nesting_depth=2),
    )

    assert_markers_redacted(sanitized.evidence, (marker,))
    serialized = json.dumps(sanitized.evidence)
    if marker in serialized or "[TRUNCATED: nesting limit]" not in serialized:
        raise AssertionError("deep evidence was not safely replaced at the configured depth")


def test_final_serialized_input_respects_byte_limit():
    evidence = {
        "persisted": [
            {"diagnostic": f"frame {index}: /srv/application/module.py:{index} " + ("z" * 900)}
            for index in range(30)
        ]
    }
    limits = SanitizationLimits(
        max_input_bytes=1600,
        max_text_chars=400,
        max_evidence_items=50,
        max_nesting_depth=8,
    )

    sanitized = sanitize_investigation_input(
        make_investigation_input(evidence=evidence),
        limits=limits,
    )
    provider_payload = sanitized.model_dump(mode="json", exclude={"correlation_id"})
    encoded = json.dumps(
        provider_payload,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")

    assert len(encoded) <= limits.max_input_bytes
    assert sanitized.error_message.startswith("TypeError")


def test_tight_byte_budget_keeps_required_diagnostics_nonempty():
    limits = SanitizationLimits(max_input_bytes=900, max_text_chars=8192)
    request = make_investigation_input(
        application_name="application-name-" + ("a" * 220),
        environment="environment-" + ("e" * 80),
        error_type="rendering-error-" + ("r" * 220),
        error_message="STACKTRACE " + ("frame /srv/app/handler.py:219 " * 100),
        source="frontend" + ("s" * 40),
        source_revision="revision-" + ("v" * 240),
        evidence={"persisted": [{"log": "diagnostic " + ("d" * 1000)}]},
    )

    sanitized = sanitize_investigation_input(request, limits=limits)
    payload = sanitized.model_dump(mode="json", exclude={"correlation_id"})
    encoded = json.dumps(payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()

    assert len(encoded) <= limits.max_input_bytes
    assert all(
        getattr(sanitized, field_name)
        for field_name in (
            "incident_id",
            "application_name",
            "environment",
            "error_type",
            "error_message",
            "source",
        )
    )
    assert "[TRUNCATED]" in json.dumps(payload)


def test_provider_settings_use_requested_environment_names(monkeypatch):
    from shared.config import ProviderSettings

    monkeypatch.setenv("AI_INVESTIGATION_MAX_INPUT_BYTES", "65536")
    monkeypatch.setenv("AI_INVESTIGATION_MAX_TEXT_CHARS", "8192")
    monkeypatch.setenv("AI_INVESTIGATION_MAX_EVIDENCE_ITEMS", "50")
    monkeypatch.setenv("AI_INVESTIGATION_MAX_NESTING_DEPTH", "8")

    settings = ProviderSettings(_env_file=None)

    assert settings.investigation_max_input_bytes == 65536
    assert settings.investigation_max_text_chars == 8192
    assert settings.investigation_max_evidence_items == 50
    assert settings.investigation_max_nesting_depth == 8


@pytest.mark.asyncio
async def test_both_provider_boundaries_receive_all_fields_sanitized():
    marker = "synthetic-top-level-secret"
    request = make_investigation_input(
        incident_id=f"incident api_key={marker}",
        application_name=f"app password={marker}",
        environment=f"env token={marker}",
        error_type=f"failure secret={marker}",
        source=f"frontend bearer={marker}",
        source_revision=f"revision client_secret={marker}",
        error_message=f"failed on /src/view.py:42 key={marker}",
        evidence={"log": {"message": f"stack at /src/view.py:42 token={marker}"}},
        correlation_id="correlation-context-not-for-model",
    )

    mock_provider = MockAIProvider()
    await mock_provider.investigate(request)
    assert_markers_redacted(
        mock_provider.last_sanitized_request.model_dump(mode="json"),
        (
            marker,
            "test-api-key-value",
            "test-bearer-value",
            "test-password-value",
            "test-db-password",
            "AKIATESTTESTTESTTEST",
            "test-aws-secret-value",
        ),
    )
    assert mock_provider.last_sanitized_request.correlation_id is None

    completions = FakeCompletions()
    client = SimpleNamespace(chat=SimpleNamespace(completions=completions))
    openai_provider = OpenAIProvider(
        api_key="test-only-key",
        model="test-model",
        client=client,
    )
    await openai_provider.investigate(request)
    assert_markers_redacted(
        completions.last_payload["messages"][-1]["content"],
        (
            marker,
            "correlation-context-not-for-model",
            "test-api-key-value",
            "test-bearer-value",
            "test-password-value",
            "test-db-password",
            "AKIATESTTESTTESTTEST",
            "test-aws-secret-value",
        ),
    )
    assert "failed on /src/view.py:42" in completions.last_payload["messages"][-1]["content"]
