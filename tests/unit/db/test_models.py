"""Unit tests for database models and entity creation.

Tests model creation, enum constraints, and relationships.
Uses SQLite for unit tests — no PostgreSQL required.

See design.md §9.2.
"""

import os
import uuid

import pytest
from sqlalchemy import inspect, select
from sqlalchemy.ext.asyncio import AsyncSession

from core_api.db.models import Incident, IncidentEvidence
from shared.models.workflow import ExecutionMode, WorkflowState


@pytest.mark.asyncio
async def test_incident_creation(db_session: AsyncSession):
    """Test creating an Incident with default state DETECTED."""
    incident = Incident(
        application_name="demo-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Application failed to render",
        source="frontend",
    )
    db_session.add(incident)
    await db_session.flush()

    assert incident.id is not None
    assert isinstance(incident.id, uuid.UUID)
    assert incident.status == WorkflowState.DETECTED
    assert incident.execution_mode == ExecutionMode.HUMAN_APPROVED
    assert incident.created_at is not None


@pytest.mark.asyncio
async def test_incident_evidence_creation(db_session: AsyncSession):
    """Test creating IncidentEvidence linked to an Incident."""
    incident = Incident(
        application_name="demo-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Application failed to render",
        source="frontend",
    )
    db_session.add(incident)
    await db_session.flush()

    evidence = IncidentEvidence(
        incident_id=incident.id,
        evidence_type="log",
        evidence_reference="console error: TypeError at Dashboard.tsx:42",
    )
    db_session.add(evidence)
    await db_session.flush()

    assert evidence.id is not None
    assert evidence.incident_id == incident.id


@pytest.mark.asyncio
async def test_incident_status_update(db_session: AsyncSession):
    """Test updating incident workflow status."""
    incident = Incident(
        application_name="demo-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Application failed to render",
        source="frontend",
    )
    db_session.add(incident)
    await db_session.flush()

    incident.status = WorkflowState.INVESTIGATING
    await db_session.flush()

    result = await db_session.get(Incident, incident.id)
    assert result is not None
    assert result.status == WorkflowState.INVESTIGATING


@pytest.mark.asyncio
async def test_all_workflow_states_are_valid(db_session: AsyncSession):
    """Test that all 20 workflow states can be set on an incident."""
    for state in WorkflowState:
        incident = Incident(
            application_name="test",
            environment="test",
            error_type="test",
            error_message="test",
            source="frontend",
            status=state,
        )
        db_session.add(incident)
        await db_session.flush()
        assert incident.status == state


# ---------------------------------------------------------------------------
# PolicyDecision.reason nullability tests
# These tests are synchronous and require no database connection.
# ---------------------------------------------------------------------------


def test_policy_decision_reason_is_not_nullable_in_model_metadata():
    """PolicyDecision.reason must be non-nullable in SQLAlchemy model metadata.

    AD §11.5: 'Every risk decision must record ... reason.'
    Verifies the mapped column property directly — no database connection needed.
    """
    from recovery_orchestrator.db.models import PolicyDecision

    mapper = inspect(PolicyDecision)
    col = mapper.columns["reason"]
    assert col.nullable is False, (
        "PolicyDecision.reason must be non-nullable (AD §11.5 requires every "
        "risk decision to record a reason)"
    )


def test_policy_decision_reason_is_not_nullable_in_migration():
    """The Alembic migration must define policy_decisions.reason as nullable=False.

    Parses the migration source file directly — no database connection needed.
    Verifies the column definition string contains the correct nullability flag.
    """
    migration_path = os.path.join(
        os.path.dirname(__file__),
        "..", "..", "..",
        "alembic", "versions", "001_initial_schema.py",
    )
    migration_path = os.path.normpath(migration_path)

    with open(migration_path, encoding="utf-8") as f:
        source = f.read()

    # Locate the policy_decisions table block
    table_start = source.find('"policy_decisions"')
    assert table_start != -1, "policy_decisions table not found in migration"

    # Find the next op.create_table call after the policy_decisions block to
    # establish the end boundary (incident_reports table follows immediately)
    table_end = source.find("op.create_table", table_start + 1)
    policy_decisions_block = source[table_start:table_end]

    # The reason column line must carry nullable=False, not nullable=True
    assert '"reason"' in policy_decisions_block, (
        "reason column not found in policy_decisions migration block"
    )
    assert 'nullable=False' in policy_decisions_block, (
        "policy_decisions.reason must be defined with nullable=False in the migration "
        "(AD §11.5 requires every risk decision to record a reason)"
    )
    # Belt-and-braces: confirm nullable=True is not present for reason
    # Extract only the reason column line for precision
    reason_line = next(
        line for line in policy_decisions_block.splitlines()
        if '"reason"' in line
    )
    assert "nullable=False" in reason_line, (
        f"reason column line should contain nullable=False, got: {reason_line.strip()}"
    )
    assert "nullable=True" not in reason_line, (
        f"reason column line must not contain nullable=True, got: {reason_line.strip()}"
    )
