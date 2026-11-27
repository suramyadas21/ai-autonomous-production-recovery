"""Unit tests for repository pattern.

Tests CRUD operations through repositories, verifying that the base
repository pattern works correctly and that service-specific methods
function as expected.

See design.md §9.2.
"""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from core_api.db.models import Incident
from core_api.db.repositories.incident_repository import IncidentRepository
from shared.models.workflow import WorkflowState


@pytest.mark.asyncio
async def test_incident_repository_create(db_session: AsyncSession):
    """Test creating an incident through the repository."""
    repo = IncidentRepository(db_session)
    incident = await repo.create(
        application_name="demo-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Application failed to render",
        source="frontend",
    )
    assert incident.id is not None
    assert incident.status == WorkflowState.DETECTED


@pytest.mark.asyncio
async def test_incident_repository_get_by_id(db_session: AsyncSession):
    """Test retrieving an incident by ID."""
    repo = IncidentRepository(db_session)
    created = await repo.create(
        application_name="demo-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Application failed to render",
        source="frontend",
    )
    found = await repo.get_by_id(created.id)
    assert found is not None
    assert found.application_name == "demo-app"


@pytest.mark.asyncio
async def test_incident_repository_update_status(db_session: AsyncSession):
    """Test updating incident status through the repository."""
    repo = IncidentRepository(db_session)
    incident = await repo.create(
        application_name="demo-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Application failed to render",
        source="frontend",
    )
    updated = await repo.update_status(incident, WorkflowState.INVESTIGATING.value)
    assert updated.status == WorkflowState.INVESTIGATING


@pytest.mark.asyncio
async def test_incident_repository_list_by_status(db_session: AsyncSession):
    """Test listing incidents filtered by status."""
    repo = IncidentRepository(db_session)
    await repo.create(
        application_name="app1",
        environment="local",
        error_type="error",
        error_message="msg",
        source="frontend",
    )
    await repo.create(
        application_name="app2",
        environment="local",
        error_type="error",
        error_message="msg",
        source="frontend",
        status=WorkflowState.INVESTIGATING,
    )

    detected = await repo.list_by_status(WorkflowState.DETECTED.value)
    assert len(detected) == 1
    assert detected[0].application_name == "app1"

    investigating = await repo.list_by_status(WorkflowState.INVESTIGATING.value)
    assert len(investigating) == 1
    assert investigating[0].application_name == "app2"
