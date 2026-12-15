"""Authenticated independent validation API for persisted patch proposals."""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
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
    validate_relative_file_path,
    validate_unified_diff,
)
from patch_validation.validation.source_snapshot import (
    SourceSnapshot,
    SourceSnapshotError,
    SourceSnapshotResolver,
    TRUSTED_REPOSITORY_ID,
    resolver_from_settings,
)
from patch_validation.validation.runner import (
    IsolatedValidationRunner,
    ValidationContext,
    get_validation_runner,
)
from patch_validation.validation.schemas import ValidationResponse
from shared.config import get_settings
from shared.models.patch import GenerationStatus, PatchStatus
from shared.models.validation import ValidationFailureCategory, ValidationStatus

router = APIRouter(prefix="/api/v1/incidents", tags=["patch-validation"])


def get_source_snapshot_resolver() -> SourceSnapshotResolver | None:
    """Build only from operator settings; unavailable config remains fail-closed."""
    try:
        return resolver_from_settings(get_settings())
    except (OSError, SourceSnapshotError, ValueError):
        return None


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


def _snapshot_evidence(fingerprint: str, snapshot: SourceSnapshot) -> dict:
    return {
        "patch_fingerprint": fingerprint,
        "repository_identity": snapshot.repository_identity,
        "resolved_commit_sha": snapshot.commit_sha,
        "source_snapshot_digest": snapshot.digest,
        "exclusion_policy_version": snapshot.exclusion_policy_version,
    }


def _validated_paths(value: object) -> tuple[str, ...] | None:
    if not isinstance(value, list) or not value or not all(isinstance(path, str) for path in value):
        return None
    try:
        paths = tuple(validate_relative_file_path(path) for path in value)
    except ValueError:
        return None
    if len(paths) != len(set(paths)):
        return None
    return paths


def _paths_exist_in_snapshot(snapshot: SourceSnapshot, paths: tuple[str, ...]) -> bool:
    try:
        root = snapshot.path.resolve(strict=True)
        for name in paths:
            target = (root / Path(*PurePosixPath(name).parts)).resolve(strict=True)
            target.relative_to(root)
            if not target.is_file():
                return False
        return True
    except (OSError, RuntimeError, ValueError):
        return False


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
    source_resolver: Annotated[
        SourceSnapshotResolver | None, Depends(get_source_snapshot_resolver)
    ],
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
        patch.status = PatchStatus.AWAITING_APPROVAL
        patch.updated_at = datetime.now(timezone.utc)
        await session.flush()
    if (
        patch.generation_status != GenerationStatus.COMPLETED
        or patch.status not in (
            PatchStatus.AWAITING_APPROVAL,
            PatchStatus.PROPOSED,
            PatchStatus.VALIDATED,
        )
        or not patch.patch_content
        or not patch.source_revision
    ):
        return _response(
            request, outcome="BLOCKED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            details="Patch proposal is not ready for validation",
        )
    permitted_paths = _validated_paths(patch.permitted_paths)
    if permitted_paths is None:
        return _response(
            request, outcome="BLOCKED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            details="Patch permitted-path allowlist is unavailable or invalid",
        )
    patch_version = patch.version
    patch_source_revision = patch.source_revision
    fingerprint = _fingerprint(patch)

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
    if (
        investigation.incident_id != str(incident_id)
        or investigation.investigation_id != str(patch.investigation_id)
    ):
        return _response(
            request, outcome="BLOCKED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            details="Persisted investigation identity could not be verified",
        )
    if not investigation.source_revision:
        return _response(
            request, outcome="BLOCKED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            details="Persisted investigation has no source revision",
        )
    if investigation.source_revision.lower() != patch_source_revision.lower():
        return _response(
            request, outcome="BLOCKED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            details="Patch source revision does not match persisted investigation",
        )
    if source_resolver is None:
        return _response(
            request, outcome="BLOCKED", patch_id=patch.id,
            patch_version=patch.version, source_revision=patch.source_revision,
            details="Trusted source repository is unavailable",
        )

    snapshot: SourceSnapshot | None = None
    run: ValidationRun | None = None
    try:
        # The requested revision comes only from the persisted Investigation.
        snapshot = source_resolver.resolve(
            repository_identity=TRUSTED_REPOSITORY_ID,
            requested_revision=investigation.source_revision,
            investigation_source_revision=investigation.source_revision,
        )
        with snapshot:
            if (
                snapshot.repository_identity != TRUSTED_REPOSITORY_ID
                or snapshot.commit_sha.lower() != investigation.source_revision.lower()
                or snapshot.source_revision.lower() != investigation.source_revision.lower()
                or not re.fullmatch(r"[0-9a-fA-F]{64}", snapshot.digest or "")
                or not snapshot.exclusion_policy_version
                or not snapshot.verify_integrity()
            ):
                return _response(
                    request, outcome="BLOCKED", patch_id=patch.id,
                    patch_version=patch.version, source_revision=patch.source_revision,
                    details="Trusted source snapshot integrity could not be verified",
                )
            if not _paths_exist_in_snapshot(snapshot, permitted_paths):
                return _response(
                    request, outcome="BLOCKED", patch_id=patch.id,
                    patch_version=patch.version, source_revision=patch.source_revision,
                    details="Patch permitted paths are not present in the trusted snapshot",
                )

            # Refresh before admission so a concurrent proposal edit cannot
            # change the evaluated version, diff, revision, or path boundary.
            await session.refresh(patch)
            if (
                patch.version != patch_version
                or patch.source_revision != patch_source_revision
                or _fingerprint(patch) != fingerprint
                or _validated_paths(patch.permitted_paths) != permitted_paths
            ):
                return _response(
                    request, outcome="BLOCKED", patch_id=patch.id,
                    patch_version=patch.version, source_revision=patch.source_revision,
                    details="Patch proposal changed during source verification",
                )

            readiness = getattr(runner, "is_ready", None)
            worker_ready = await readiness() if readiness is not None else runner.is_available
            if not runner.is_available or not worker_ready:
                return _response(
                    request, outcome="BLOCKED", patch_id=patch.id,
                    patch_version=patch.version, source_revision=patch.source_revision,
                    details="Isolated validation environment is unavailable",
                )

            snapshot_evidence = _snapshot_evidence(fingerprint, snapshot)
            run = await run_repository.create(
                patch_id=patch.id,
                patch_version=patch_version,
                source_revision=investigation.source_revision,
                patch_fingerprint=fingerprint,
                validation_status=ValidationStatus.ABANDONED,
                failure_category=ValidationFailureCategory.INFRASTRUCTURE_TRANSIENT,
                security_check_results={"source_snapshot": snapshot_evidence},
                started_at=datetime.now(timezone.utc),
                completed_at=None,
                abandoned_reason="VALIDATION_IN_PROGRESS",
            )
            await session.flush()

            try:
                validate_unified_diff(patch.patch_content, set(permitted_paths))
            except InvalidPatchOutputError:
                run.validation_status = ValidationStatus.FAILED
                run.failure_category = ValidationFailureCategory.SUBSTANTIVE
                run.failure_details = "Patch integrity or permitted-path validation failed"
                run.security_check_results = {
                    "status": "failed",
                    "check": "patch_integrity_and_permitted_paths",
                    "source_snapshot": snapshot_evidence,
                }
                run.abandoned_reason = None
                run.completed_at = datetime.now(timezone.utc)
                patch.status = PatchStatus.FAILED
                patch.updated_at = run.completed_at
                return _response(
                    request, outcome="FAILED", patch_id=patch.id,
                    patch_version=patch_version, source_revision=investigation.source_revision,
                    validation=run, results={}, evidence=snapshot_evidence,
                    details=run.failure_details,
                )

            context = ValidationContext(
                snapshot=snapshot,
                patch_id=str(patch.id),
                patch_version=patch_version,
                patch_fingerprint=fingerprint,
                source_revision=investigation.source_revision,
                patch_diff=patch.patch_content,
                permitted_paths=permitted_paths,
                validation_id=str(run.id),
            )
            checks = await runner.run(context=context)
    except asyncio.CancelledError:
        if run is not None:
            run.validation_status = ValidationStatus.ABANDONED
            run.failure_category = ValidationFailureCategory.INFRASTRUCTURE_TRANSIENT
            run.failure_details = "Isolated validation was cancelled"
            run.abandoned_reason = "INFRASTRUCTURE_TRANSIENT"
            run.completed_at = datetime.now(timezone.utc)
            try:
                await asyncio.shield(session.commit())
            except Exception:
                pass
        raise
    except Exception:
        if run is None:
            return _response(
                request, outcome="BLOCKED", patch_id=patch.id,
                patch_version=patch.version, source_revision=patch.source_revision,
                details="Trusted source snapshot or isolation prerequisites are unavailable",
            )
        run.validation_status = ValidationStatus.ABANDONED
        run.failure_category = ValidationFailureCategory.INFRASTRUCTURE_TRANSIENT
        run.failure_details = "Isolated validation environment could not complete"
        run.abandoned_reason = "INFRASTRUCTURE_TRANSIENT"
        run.completed_at = datetime.now(timezone.utc)
        return _response(
            request, outcome="ABANDONED", patch_id=patch.id,
            patch_version=patch_version, source_revision=investigation.source_revision,
            validation=run, evidence=_snapshot_evidence(fingerprint, snapshot),
            details=run.failure_details,
        )

    snapshot_evidence = _snapshot_evidence(fingerprint, snapshot)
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
    run.security_check_results = {**results["security"], "source_snapshot": snapshot_evidence}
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
        patch_version=patch_version, source_revision=investigation.source_revision,
        validation=run, results=results, evidence=snapshot_evidence, details=details,
    )
