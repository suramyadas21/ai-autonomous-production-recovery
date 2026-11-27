"""Authenticated independent validation API for persisted patch proposals."""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from patch_validation.auth import require_recovery_orchestrator
from patch_validation.clients.ai_investigation import (
    AIInvestigationRecordClient,
    AIInvestigationRecordClientError,
    AIInvestigationRecordNotFoundError,
)
from patch_validation.db.models import PatchProposal, ValidationRun
from patch_validation.db.repositories.patch_repository import PatchProposalRepository
from patch_validation.db.repositories.validation_repository import ValidationRunRepository
from patch_validation.patch_generation.routers import (
    get_investigation_record_client,
    get_session,
)
from patch_validation.patch_generation.validation import (
    InvalidPatchOutputError,
    validate_unified_diff,
)
from patch_validation.validation.runner import (
    IsolatedValidationRunner,
    ValidationInfrastructureError,
    get_validation_runner,
)
from patch_validation.validation.schemas import ValidationResponse
from shared.models.patch import GenerationStatus, PatchStatus
from shared.models.validation import ValidationFailureCategory, ValidationStatus

router = APIRouter(prefix="/api/v1/incidents", tags=["patch-validation"])


def _fingerprint(patch: PatchProposal) -> str:
    payload = json.dumps(
        {
            "patch_id": str(patch.id),
            "patch_version": patch.version,
            "source_revision": patch.source_revision,
            "patch_diff": patch.patch_content,
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def _response(
    request: Request,
    *,
    outcome: str,
    patch_id: uuid.UUID,
    patch_version: int | None = None,
    source_revision: str | None = None,
    validation: ValidationRun | None = None,
    results: dict | None = None,
    evidence: dict | None = None,
    details: str | None = None,
) -> ValidationResponse:
    return ValidationResponse(
        outcome=outcome,
        validation_id=validation.id if validation else None,
        validation_status=(validation.validation_status.value if validation else None),
        patch_id=patch_id,
        patch_version=patch_version,
        source_revision=source_revision,
        failure_category=(validation.failure_category.value if validation and validation.failure_category else None),
        test_results=results,
        evidence=evidence or {},
        details=details,
        request_id=request.state.request_id,
        correlation_id=request.state.correlation_id,
    )


@router.post(
    "/{incident_id}/patches/{patch_id}/validations",
    response_model=ValidationResponse,
    dependencies=[Depends(require_recovery_orchestrator)],
)
async def validate_patch(
    incident_id: uuid.UUID,
    patch_id: uuid.UUID,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    investigation_client: Annotated[
        AIInvestigationRecordClient, Depends(get_investigation_record_client)
    ],
    runner: Annotated[IsolatedValidationRunner, Depends(get_validation_runner)],
) -> ValidationResponse:
    patch = await PatchProposalRepository(session).get_by_id(patch_id)
    if patch is None or patch.incident_id != incident_id:
        return _response(
            request, outcome="BLOCKED", patch_id=patch_id,
            details="Patch proposal is unavailable for validation",
        )
    run_repository = ValidationRunRepository(session)
    current_fingerprint = _fingerprint(patch)
    latest_run = await run_repository.get_latest_by_patch(patch.id)
    if patch.status == PatchStatus.VALIDATED and (
        latest_run is None
        or latest_run.validation_status != ValidationStatus.PASSED
        or latest_run.patch_fingerprint != current_fingerprint
    ):
        # A changed or historically un-fingerprinted proposal loses its prior
        # validation eligibility before any new check is attempted.
        patch.status = PatchStatus.PROPOSED
        patch.updated_at = datetime.now(timezone.utc)
        await session.flush()
    if (
        patch.generation_status != GenerationStatus.COMPLETED
        or patch.status not in (PatchStatus.PROPOSED, PatchStatus.VALIDATED)
        or not patch.patch_content
        or not patch.source_revision
        or not patch.permitted_paths
    ):
        return _response(
            request, outcome="BLOCKED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            details="Patch proposal is not ready for validation",
        )

    try:
        investigation = await investigation_client.get_investigation(
            str(incident_id), str(patch.investigation_id),
            request_id=request.state.request_id,
            correlation_id=request.state.correlation_id,
        )
    except (AIInvestigationRecordNotFoundError, AIInvestigationRecordClientError):
        return _response(
            request, outcome="BLOCKED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            details="Persisted investigation could not be verified",
        )
    if not investigation.source_revision:
        return _response(
            request, outcome="BLOCKED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            details="Persisted investigation has no source revision",
        )
    if investigation.source_revision != patch.source_revision:
        return _response(
            request, outcome="BLOCKED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            details="Patch source revision does not match persisted investigation",
        )
    if not runner.is_available:
        return _response(
            request, outcome="BLOCKED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            details="Isolated validation environment is unavailable",
        )

    now = datetime.now(timezone.utc)
    fingerprint = _fingerprint(patch)
    run = await run_repository.create(
        patch_id=patch.id,
        patch_version=patch.version,
        source_revision=patch.source_revision,
        patch_fingerprint=fingerprint,
        validation_status=ValidationStatus.ABANDONED,
        failure_category=ValidationFailureCategory.INFRASTRUCTURE_TRANSIENT,
        started_at=now,
        completed_at=None,
        abandoned_reason="VALIDATION_IN_PROGRESS",
    )
    await session.flush()

    try:
        validate_unified_diff(patch.patch_content, set(patch.permitted_paths))
    except InvalidPatchOutputError:
        run.validation_status = ValidationStatus.FAILED
        run.failure_category = ValidationFailureCategory.SUBSTANTIVE
        run.failure_details = "Patch integrity or permitted-path validation failed"
        run.security_check_results = {
            "status": "failed",
            "check": "patch_integrity_and_permitted_paths",
        }
        run.abandoned_reason = None
        run.completed_at = datetime.now(timezone.utc)
        patch.status = PatchStatus.FAILED
        patch.updated_at = run.completed_at
        return _response(
            request, outcome="FAILED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            validation=run, results={},
            evidence={"patch_fingerprint": fingerprint, "structural_check": "failed"},
            details=run.failure_details,
        )

    run.security_check_results = {
        "status": "passed",
        "check": "patch_integrity_and_permitted_paths",
    }
    try:
        checks = await runner.run(
            patch_id=str(patch.id),
            patch_version=patch.version,
            patch_diff=patch.patch_content,
            source_revision=patch.source_revision,
        )
    except ValidationInfrastructureError:
        run.validation_status = ValidationStatus.ABANDONED
        run.failure_category = ValidationFailureCategory.INFRASTRUCTURE_TRANSIENT
        run.failure_details = "Isolated validation environment could not complete"
        run.abandoned_reason = "INFRASTRUCTURE_TRANSIENT"
        run.completed_at = datetime.now(timezone.utc)
        return _response(
            request, outcome="ABANDONED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            validation=run, evidence={"patch_fingerprint": fingerprint},
            details=run.failure_details,
        )
    except Exception:
        run.validation_status = ValidationStatus.ABANDONED
        run.failure_category = ValidationFailureCategory.INFRASTRUCTURE_TRANSIENT
        run.failure_details = "Isolated validation environment could not complete"
        run.abandoned_reason = "INFRASTRUCTURE_TRANSIENT"
        run.completed_at = datetime.now(timezone.utc)
        return _response(
            request, outcome="ABANDONED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            validation=run, evidence={"patch_fingerprint": fingerprint},
            details=run.failure_details,
        )

    results = {
        name: {"passed": result.passed, "evidence": result.evidence}
        for name, result in (
            ("unit", checks.unit),
            ("integration", checks.integration),
            ("contract", checks.contract),
            ("security", checks.security),
        )
    }
    all_passed = all(result["passed"] for result in results.values())
    run.unit_test_results = results["unit"]
    run.integration_test_results = results["integration"]
    run.contract_test_results = results["contract"]
    run.security_check_results = results["security"]
    run.completed_at = datetime.now(timezone.utc)
    run.abandoned_reason = None
    if all_passed:
        run.validation_status = ValidationStatus.PASSED
        run.failure_category = None
        patch.status = PatchStatus.VALIDATED
        details = None
        outcome = "PASSED"
    else:
        run.validation_status = ValidationStatus.FAILED
        run.failure_category = ValidationFailureCategory.SUBSTANTIVE
        run.failure_details = "One or more mandatory validation checks failed"
        patch.status = PatchStatus.FAILED
        details = run.failure_details
        outcome = "FAILED"
    patch.updated_at = run.completed_at
    return _response(
        request, outcome=outcome, patch_id=patch.id,
        patch_version=patch.version, source_revision=patch.source_revision,
        validation=run, results=results,
        evidence={"patch_fingerprint": fingerprint}, details=details,
    )
