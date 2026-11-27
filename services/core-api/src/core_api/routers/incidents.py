"""Incident registration and retrieval endpoints.

Implements task 3.1–3.6:
  POST   /api/v1/incidents            — create incident (R1 AC1-5)
  GET    /api/v1/incidents            — list incidents
  GET    /api/v1/incidents/{id}       — retrieve incident details
  GET    /api/v1/incidents/{id}/status — retrieve workflow status

Authorisation:
  architecture-design.md §6.3: Operators (and above) may create and view incidents.
  Endpoints are protected — unauthenticated requests receive 401.

Idempotency (architecture-design.md §7.5, §5.4):
  POST /api/v1/incidents accepts an Idempotency-Key header.
  Records are persisted in the idempotency_records table owned by Core API.
  The database UNIQUE constraint on (idempotency_key, operation_type) is the
  concurrency guard — no application-level locking is required.

  Lifecycle:
    1. INSERT PROCESSING record atomically via unique constraint.
    2. Create the Incident + IncidentEvidence.
    3. UPDATE the record to COMPLETED with result_reference and result_snapshot.
       Steps 2–3 happen in the same DB session (committed together).
    4. Repeated request: read COMPLETED → return stored snapshot (no new Incident).
    5. Same key, different fingerprint: 409 CONFLICT.
    6. Record in PROCESSING (interrupted previous operation): 409 with instruction
       to use a new key.
    7. Expired record: treated as if it never existed — fresh operation proceeds.

  RecoveryExecution.idempotency_key is exclusively for recovery execution
  operations and must not be used for incident creation.

Data ownership:
  Only the Core API reads and writes the incidents, incident_evidence and
  idempotency_records tables through their respective repositories.
  architecture-design.md §13.4.
"""

from __future__ import annotations

import hashlib
import json
import uuid
from datetime import datetime, timedelta, timezone
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from core_api.auth import AuthenticatedUser, UserRole, get_authenticated_user, require_role
from core_api.db.models import IdempotencyStatus
from core_api.db.repositories.idempotency_repository import IdempotencyRepository
from core_api.db.repositories.incident_repository import (
    IncidentEvidenceRepository,
    IncidentRepository,
)
from core_api.dependencies import (
    get_correlation_id,
    get_db,
    get_idempotency_key,
    get_request_id,
)
from core_api.schemas import (
    CreateIncidentRequest,
    CreateIncidentResponse,
    IncidentDetailResponse,
    IncidentListItem,
    IncidentListResponse,
    IncidentStatusResponse,
)
from shared.config import get_settings
from shared.models.workflow import WorkflowState

router = APIRouter(prefix="/api/v1/incidents", tags=["incidents"])

_OPERATION_CREATE_INCIDENT = "CREATE_INCIDENT"


def _payload_hash(body: CreateIncidentRequest) -> str:
    """SHA-256 hex digest of the canonical JSON request body.

    architecture-design.md §5.4: request_fingerprint.
    """
    canonical = json.dumps(body.model_dump(), sort_keys=True, default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()


def _expires_at() -> datetime:
    """Compute expiry timestamp from the configured retention period."""
    settings = get_settings()
    return datetime.now(timezone.utc) + timedelta(
        seconds=settings.idempotency_retention_seconds
    )


# ── Endpoints ─────────────────────────────────────────────────────────────────

@router.post(
    "",
    status_code=status.HTTP_201_CREATED,
    response_model=CreateIncidentResponse,
    summary="Create an incident",
)
async def create_incident(
    body: CreateIncidentRequest,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[AuthenticatedUser, Depends(require_role(UserRole.OPERATOR, UserRole.ADMINISTRATOR))],
    request_id: Annotated[str, Depends(get_request_id)],
    correlation_id: Annotated[str, Depends(get_correlation_id)],
    idempotency_key: Annotated[str | None, Depends(get_idempotency_key)],
) -> CreateIncidentResponse:
    """Create an incident with a unique incident ID.

    R1 AC1: authorized client submits valid incident details → incident created.
    R1 AC2: records application details, error info, evidence, timestamp, initial state.
    R1 AC3: invalid request → structured error (handled by RequestValidationError).
    R1 AC4: status available through API after creation.
    R1 AC5: correlation ID assigned.
    architecture-design.md §4.3: request/response contract.
    """
    idem_repo = IdempotencyRepository(session)
    fingerprint = _payload_hash(body)

    if idempotency_key:
        # ── Idempotency pre-check ──────────────────────────────────────
        # Try to atomically claim the key by inserting a PROCESSING record.
        # The DB unique constraint prevents two concurrent requests from both
        # succeeding. Only one caller gets owned=True.
        record, owned = await idem_repo.insert_processing(
            idempotency_key=idempotency_key,
            operation_type=_OPERATION_CREATE_INCIDENT,
            request_fingerprint=fingerprint,
            expires_at=_expires_at(),
        )

        if not owned:
            # Another record exists for this key — examine it.
            if idem_repo.is_expired(record):
                # Expired: try to reclaim the record in place.
                record, owned = await idem_repo.reclaim_expired(
                    record=record,
                    request_fingerprint=fingerprint,
                    expires_at=_expires_at(),
                )
                if not owned:
                    # Reclaim failed — another caller may have already
                    # reclaimed or the record was deleted.  Retry
                    # insert_processing to try to claim the key slot.
                    record, owned = await idem_repo.insert_processing(
                        idempotency_key=idempotency_key,
                        operation_type=_OPERATION_CREATE_INCIDENT,
                        request_fingerprint=fingerprint,
                        expires_at=_expires_at(),
                    )
                    if not owned:
                        # Another caller owns the key — apply normal
                        # response logic.  Never proceed to incident
                        # creation without owning the record.
                        if record is None:
                            raise HTTPException(
                                status_code=status.HTTP_409_CONFLICT,
                                detail=(
                                    "Unable to claim the Idempotency-Key. "
                                    "Please retry with a new key."
                                ),
                            )
                        elif record.execution_status == IdempotencyStatus.COMPLETED:
                            if record.request_fingerprint == fingerprint:
                                # Same key, same payload, COMPLETED → replay
                                return CreateIncidentResponse(
                                    **record.result_snapshot
                                )
                            else:
                                # Same key, different payload → CONFLICT
                                raise HTTPException(
                                    status_code=status.HTTP_409_CONFLICT,
                                    detail=(
                                        "Idempotency-Key has already been "
                                        "used with a different request payload"
                                    ),
                                )
                        elif record.execution_status == IdempotencyStatus.PROCESSING:
                            raise HTTPException(
                                status_code=status.HTTP_409_CONFLICT,
                                detail=(
                                    "A previous operation for this "
                                    "Idempotency-Key did not complete. "
                                    "Use a new Idempotency-Key to retry."
                                ),
                            )
                        else:
                            raise HTTPException(
                                status_code=status.HTTP_409_CONFLICT,
                                detail=(
                                    "Idempotency-Key has already been "
                                    "used with a different request payload"
                                ),
                            )
                # owned is True (from reclaim or from retry insert) —
                # fall through to incident creation
            elif record.execution_status == IdempotencyStatus.COMPLETED:
                if record.request_fingerprint == fingerprint:
                    # Same key, same payload, COMPLETED → return stored snapshot.
                    return CreateIncidentResponse(**record.result_snapshot)
                else:
                    # Same key, different payload → CONFLICT.
                    raise HTTPException(
                        status_code=status.HTTP_409_CONFLICT,
                        detail=(
                            "Idempotency-Key has already been used with a "
                            "different request payload"
                        ),
                    )
            elif record.execution_status == IdempotencyStatus.PROCESSING:
                # Previous operation started but did not complete (e.g. crash).
                # Conservative: reject to prevent silent duplicate creation.
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "A previous operation for this Idempotency-Key did not "
                        "complete. Use a new Idempotency-Key to retry."
                    ),
                )
            else:
                # CONFLICT status — previous payload mismatch was recorded.
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail=(
                        "Idempotency-Key has already been used with a "
                        "different request payload"
                    ),
                )

    # ── Create the incident ────────────────────────────────────────────────
    incident_repo = IncidentRepository(session)
    evidence_repo = IncidentEvidenceRepository(session)

    incident = await incident_repo.create(
        application_name=body.application_name,
        environment=body.environment,
        error_type=body.error_type,
        error_message=body.error_message,
        source=body.source,
        correlation_id=correlation_id,
    )

    # Transition to CREATED immediately upon successful registration (T-01)
    incident = await incident_repo.update_status(incident, WorkflowState.CREATED.value)

    if body.evidence:
        await evidence_repo.create(
            incident_id=incident.id,
            evidence_type="metadata",
            evidence_reference="inline",
            evidence_metadata=body.evidence,
        )

    incident_status = (
        incident.status.value
        if hasattr(incident.status, "value")
        else str(incident.status)
    )

    response_data = {
        "incident_id": str(incident.id),
        "status": incident_status,
        "message": "Incident created successfully",
        "request_id": request_id,
        "correlation_id": correlation_id,
    }

    # ── Persist COMPLETED idempotency record ───────────────────────────────
    # Only when we own the PROCESSING record (or when the previous record was
    # expired and we are proceeding as a fresh operation).
    if idempotency_key and owned:
        # Reload record from session (may have been flushed above).
        record_to_complete = await idem_repo.get(
            idempotency_key, _OPERATION_CREATE_INCIDENT
        )
        if record_to_complete is not None:
            await idem_repo.mark_completed(
                record=record_to_complete,
                result_reference=incident.id,
                result_snapshot=response_data,
            )

    return CreateIncidentResponse(**response_data)


@router.get(
    "",
    response_model=IncidentListResponse,
    summary="List incidents",
)
async def list_incidents(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[AuthenticatedUser, Depends(get_authenticated_user)],
    request_id: Annotated[str, Depends(get_request_id)],
    status_filter: str | None = None,
    limit: int = 50,
) -> IncidentListResponse:
    """List incidents, optionally filtered by workflow status.

    design.md §4.2: GET /api/v1/incidents.
    All authenticated roles may list incidents.
    """
    repo = IncidentRepository(session)

    if status_filter:
        try:
            WorkflowState(status_filter)
        except ValueError:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail=f"Invalid status value: {status_filter}",
            )
        incidents = await repo.list_by_status(status_filter, limit=limit)
    else:
        incidents = await repo.list_all(limit=limit)

    items = [
        IncidentListItem(
            incident_id=str(i.id),
            application_name=i.application_name,
            environment=i.environment,
            error_type=i.error_type,
            status=i.status.value if hasattr(i.status, "value") else str(i.status),
            created_at=i.created_at,
        )
        for i in incidents
    ]

    return IncidentListResponse(
        incidents=items,
        total=len(items),
        request_id=request_id,
    )


@router.get(
    "/{incident_id}",
    response_model=IncidentDetailResponse,
    summary="Retrieve incident details",
)
async def get_incident(
    incident_id: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[AuthenticatedUser, Depends(get_authenticated_user)],
    request_id: Annotated[str, Depends(get_request_id)],
) -> IncidentDetailResponse:
    """Retrieve full incident details by incident ID.

    design.md §4.2: GET /api/v1/incidents/{incident_id}.
    R1 AC4: status available through API.
    """
    try:
        iid = uuid.UUID(incident_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="incident_id must be a valid UUID",
        )

    repo = IncidentRepository(session)
    incident = await repo.get_by_id(iid)
    if incident is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Incident not found",
        )

    evidence_repo = IncidentEvidenceRepository(session)
    evidence_items = await evidence_repo.list_by_incident(incident.id)

    return IncidentDetailResponse(
        incident_id=str(incident.id),
        application_name=incident.application_name,
        environment=incident.environment,
        error_type=incident.error_type,
        error_message=incident.error_message,
        source=incident.source,
        status=incident.status.value if hasattr(incident.status, "value") else str(incident.status),
        execution_mode=incident.execution_mode.value if hasattr(incident.execution_mode, "value") else str(incident.execution_mode),
        correlation_id=incident.correlation_id,
        evidence=[
            {
                "evidence_type": item.evidence_type,
                "evidence_reference": item.evidence_reference,
                "evidence_metadata": item.evidence_metadata,
            }
            for item in evidence_items
        ],
        created_at=incident.created_at,
        updated_at=incident.updated_at,
        request_id=request_id,
    )


@router.get(
    "/{incident_id}/status",
    response_model=IncidentStatusResponse,
    summary="Retrieve incident workflow status",
)
async def get_incident_status(
    incident_id: str,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_db)],
    user: Annotated[AuthenticatedUser, Depends(get_authenticated_user)],
    request_id: Annotated[str, Depends(get_request_id)],
    correlation_id: Annotated[str, Depends(get_correlation_id)],
) -> IncidentStatusResponse:
    """Retrieve the current workflow status of an incident.

    design.md §4.2: GET /api/v1/incidents/{incident_id}/status.
    R1 AC4: current status available through the API.
    """
    try:
        iid = uuid.UUID(incident_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="incident_id must be a valid UUID",
        )

    repo = IncidentRepository(session)
    incident = await repo.get_by_id(iid)
    if incident is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Incident not found",
        )

    return IncidentStatusResponse(
        incident_id=str(incident.id),
        status=incident.status.value if hasattr(incident.status, "value") else str(incident.status),
        request_id=request_id,
        correlation_id=correlation_id,
    )
