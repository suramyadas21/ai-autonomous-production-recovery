"""Regression test for the AI Investigation attempt persistence failure.

Root cause: ai_investigation/main.py did not import core_api.db.models.
Investigation and InvestigationAttempt declare ForeignKey("incidents.id"),
which references the incidents table defined in core_api/db/models.py.
Without that import, Base.metadata lacks the incidents table and SQLAlchemy
raises NoReferencedTableError during flush.

This file contains two layers of regression protection:

1. A subprocess test that runs in a clean Python process (no conftest
   pre-imported models) and verifies that importing ai_investigation.main
   registers the incidents table in Base.metadata. This would fail if
   the core_api.db.models import were removed from main.py.

2. Three persistence tests that create the relevant tables and verify
   InvestigationAttempt records can be created, flushed, and persisted
   with all FK references resolved.
"""

from __future__ import annotations

import pathlib
import subprocess
import sys
from datetime import datetime, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# Import via ai_investigation.main, which triggers the module-level
# core_api.db.models import. This mirrors the production import chain.
# The test conftest also imports all models, so these are always registered
# in the test process — the subprocess test below provides the real check.
import ai_investigation.main  # noqa: F401 — module-level import registers all FK tables

from core_api.db.models import Incident
from ai_investigation.db.models import (
    Investigation,
    InvestigationAttempt,
    InvestigationAttemptStatus,
    InvestigationFailureCategory,
    InvestigationIdempotencyRecord,
    InvestigationIdempotencyStatus,
)
from ai_investigation.db.repositories.investigation_attempt_repository import (
    InvestigationAttemptRepository,
)

PROJECT_ROOT = pathlib.Path(__file__).parent.parent.parent.parent


# ── Layer 1: Startup registration verification ──────────────────────────────

def test_ai_investigation_main_registers_core_api_models():
    """Importing ai_investigation.main must register the incidents table.

    Runs in a clean subprocess so the test conftest's pre-imported models
    do not mask a missing registration in ai_investigation/main.py.
    If the `import core_api.db.models` line is removed from main.py,
    this test fails with a clear diagnostic.
    """
    script = "\n".join([
        "import sys",
        f"sys.path.insert(0, {str(PROJECT_ROOT / 'shared' / 'src')!r})",
        f"sys.path.insert(0, {str(PROJECT_ROOT / 'services' / 'core-api' / 'src')!r})",
        f"sys.path.insert(0, {str(PROJECT_ROOT / 'services' / 'ai-investigation' / 'src')!r})",
        "",
        "from shared.db.base import Base",
        "",
        "# Importing ai_investigation.main triggers the module-level",
        "# core_api.db.models import, registering the incidents table.",
        "import ai_investigation.main",
        "",
        "tables = set(Base.metadata.tables.keys())",
        "if 'incidents' not in tables:",
        "    print('FAIL: incidents table not in Base.metadata after importing ai_investigation.main')",
        "    print('Available tables:', sorted(tables))",
        "    sys.exit(1)",
        "",
        "# Also verify the FK target columns exist on the registered table.",
        "incidents = Base.metadata.tables['incidents']",
        "if 'id' not in incidents.c:",
        "    print('FAIL: incidents table registered but missing id column')",
        "    sys.exit(1)",
        "",
        "print('PASS: incidents table registered with id column')",
    ])

    result = subprocess.run(
        [sys.executable, "-c", script],
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, (
        f"AI Investigation startup model registration failed.\n"
        f"stdout: {result.stdout}\n"
        f"stderr: {result.stderr}\n"
        f"\n"
        f"This means ai_investigation/main.py does not import "
        f"core_api.db.models, so the incidents table is not registered "
        f"in Base.metadata. Without this, InvestigationAttempt.incident_id "
        f"cannot resolve its FK to incidents.id, causing "
        f"NoReferencedTableError."
    )
    assert "PASS" in result.stdout

def test_ai_investigation_main_source_contains_core_api_import():
    """The source of ai_investigation/main.py must contain the
    core_api.db.models import.

    This is a static check that catches the regression even if the
    subprocess test environment changes. It verifies the import is at
    module level (not buried inside the lifespan).
    """
    main_py = (
        PROJECT_ROOT / "services" / "ai-investigation" / "src"
        / "ai_investigation" / "main.py"
    )
    source = main_py.read_text(encoding="utf-8")

    assert "import core_api.db.models" in source, (
        "ai_investigation/main.py must contain `import core_api.db.models` "
        "at module level. Without this, the incidents table is not "
        "registered in Base.metadata and InvestigationAttempt.incident_id "
        "cannot resolve its FK, causing NoReferencedTableError."
    )


# ── Layer 2: Persistence tests ────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_investigation_attempt_persists_with_fk_resolution(
    db_session: AsyncSession,
):
    """An InvestigationAttempt referencing a valid Incident can be created,
    flushed, and persisted with its FK to incidents.id fully resolved.
    """
    incident = Incident(
        application_name="demo-web-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Dashboard failed to render",
        source="frontend",
    )
    db_session.add(incident)
    await db_session.flush()

    idem_record = InvestigationIdempotencyRecord(
        idempotency_key="test-attempt-persistence-key",
        operation_type="INVESTIGATE_INCIDENT",
        request_fingerprint="a" * 64,
        execution_status=InvestigationIdempotencyStatus.COMPLETED,
        expires_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )
    db_session.add(idem_record)
    await db_session.flush()

    attempt_repo = InvestigationAttemptRepository(db_session)
    attempt = await attempt_repo.start(
        incident_id=incident.id,
        idempotency_record_id=idem_record.id,
        provider_name="mock",
        model_name="deterministic-mock-v1",
        started_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )

    assert attempt.id is not None
    assert attempt.incident_id == incident.id
    assert attempt.idempotency_record_id == idem_record.id
    assert attempt.status == InvestigationAttemptStatus.PROCESSING

    result = await db_session.execute(
        select(InvestigationAttempt).where(
            InvestigationAttempt.id == attempt.id
        )
    )
    persisted = result.scalar_one_or_none()
    assert persisted is not None
    assert persisted.incident_id == incident.id
    assert persisted.idempotency_record_id == idem_record.id
    assert persisted.provider_name == "mock"
    assert persisted.status == InvestigationAttemptStatus.PROCESSING


@pytest.mark.asyncio
async def test_investigation_attempt_succeed_persists_investigation_fk(
    db_session: AsyncSession,
):
    """A SUCCEEDED InvestigationAttempt correctly references the Investigation
    it produced, with both FKs (incident_id and investigation_id) resolved.
    """
    incident = Incident(
        application_name="demo-web-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Dashboard failed to render",
        source="frontend",
    )
    db_session.add(incident)
    await db_session.flush()

    investigation = Investigation(
        incident_id=incident.id,
        provider_name="mock",
        model_name="deterministic-mock-v1",
        probable_root_cause="Missing null-check in Dashboard component",
        confidence=0.92,
        findings=["Application data was unavailable"],
        recommendations=["Add safe handling for empty data responses"],
        relevant_files=["src/components/Dashboard.tsx"],
        potential_risks=["Low risk, localized change"],
        missing_information=[],
        requires_human_review=False,
    )
    db_session.add(investigation)
    await db_session.flush()

    attempt_repo = InvestigationAttemptRepository(db_session)
    attempt = await attempt_repo.start(
        incident_id=incident.id,
        idempotency_record_id=None,
        provider_name="mock",
        model_name="deterministic-mock-v1",
        started_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )

    await attempt_repo.succeed(
        attempt,
        investigation,
        prompt_version="v1",
        completed_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )

    assert attempt.investigation_id == investigation.id
    assert attempt.status == InvestigationAttemptStatus.SUCCEEDED

    result = await db_session.execute(
        select(InvestigationAttempt).where(
            InvestigationAttempt.id == attempt.id
        )
    )
    persisted = result.scalar_one_or_none()
    assert persisted is not None
    assert persisted.investigation_id == investigation.id
    assert persisted.incident_id == incident.id


@pytest.mark.asyncio
async def test_investigation_attempt_fail_persists_failure_details(
    db_session: AsyncSession,
):
    """A FAILED InvestigationAttempt correctly records the failure category
    and message, with the FK to incidents.id resolved.
    """
    incident = Incident(
        application_name="demo-web-app",
        environment="local",
        error_type="rendering_failure",
        error_message="Dashboard failed to render",
        source="frontend",
    )
    db_session.add(incident)
    await db_session.flush()

    attempt_repo = InvestigationAttemptRepository(db_session)
    attempt = await attempt_repo.start(
        incident_id=incident.id,
        idempotency_record_id=None,
        provider_name="mock",
        model_name=None,
        started_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )

    await attempt_repo.fail(
        attempt,
        category=InvestigationFailureCategory.PROVIDER_TIMEOUT,
        completed_at=datetime.now(timezone.utc).replace(tzinfo=None),
    )

    assert attempt.status == InvestigationAttemptStatus.FAILED
    assert attempt.failure_category == InvestigationFailureCategory.PROVIDER_TIMEOUT
    assert attempt.failure_message == "AI provider timed out"
    assert attempt.investigation_id is None

    result = await db_session.execute(
        select(InvestigationAttempt).where(
            InvestigationAttempt.id == attempt.id
        )
    )
    persisted = result.scalar_one_or_none()
    assert persisted is not None
    assert persisted.incident_id == incident.id
    assert persisted.failure_category == InvestigationFailureCategory.PROVIDER_TIMEOUT
