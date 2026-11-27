"""PostgreSQL integration coverage for Alembic revisions 001 through 009.

Set TEST_DATABASE_URL to a PostgreSQL maintenance/test database whose name
starts with ``test_`` and whose user may create and drop databases. The test
creates a uniquely named disposable database, applies migrations in order,
checks the resulting schema, and drops only that generated database.

Example::

    TEST_DATABASE_URL=postgresql+psycopg://tester:password@localhost:5432/test_admin \
        python -m pytest -m integration tests/integration/db/test_migrations.py

No SQLite or ORM ``create_all`` fixture is used by this test.
"""

from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.pool import NullPool

pytestmark = pytest.mark.integration

EXPECTED_TABLES = {
    "incidents",
    "incident_evidence",
    "investigations",
    "patch_proposals",
    "validation_runs",
    "approvals",
    "recovery_executions",
    "recovery_verifications",
    "workflow_events",
    "policy_decisions",
    "incident_reports",
    "audit_events",
    "idempotency_records",
    "investigation_idempotency_records",
    "investigation_attempts",
    "patch_generation_idempotency_records",
}

REVISIONS = ("001", "002", "003", "004", "005", "006", "007", "008", "009")
REPOSITORY_ROOT = Path(__file__).resolve().parents[3]


def _sync_postgresql_url(raw_url: str) -> URL:
    url = make_url(raw_url)
    if url.get_backend_name() != "postgresql":
        pytest.fail("TEST_DATABASE_URL must use PostgreSQL")
    if not url.database or not url.database.startswith("test_"):
        pytest.fail(
            "TEST_DATABASE_URL must connect to a dedicated maintenance database "
            "whose name starts with 'test_'"
        )
    return url.set(drivername="postgresql+psycopg")


def _migration_config(database_url: URL) -> Config:
    config = Config(str(REPOSITORY_ROOT / "alembic.ini"))
    rendered_url = database_url.render_as_string(hide_password=False)
    # Alembic ConfigParser treats '%' as interpolation syntax.
    config.set_main_option("sqlalchemy.url", rendered_url.replace("%", "%%"))
    return config


def _current_revision(engine) -> str | None:
    with engine.connect() as connection:
        result = connection.execute(
            text("SELECT version_num FROM alembic_version")
        ).scalar_one_or_none()
        return result


def test_all_alembic_revisions_upgrade_in_order_and_create_expected_schema(
    monkeypatch,
):
    maintenance_url_value = os.environ.get("TEST_DATABASE_URL")
    if not maintenance_url_value:
        pytest.skip("Set TEST_DATABASE_URL to run PostgreSQL migration integration test")

    maintenance_url = _sync_postgresql_url(maintenance_url_value)
    database_name = f"task4_migration_{uuid.uuid4().hex}"
    quoted_database_name = f'"{database_name}"'  # generated from hex; safe identifier
    admin_engine = create_engine(maintenance_url, poolclass=NullPool)
    database_created = False
    migrated_engine = None

    try:
        with admin_engine.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as connection:
            connection.exec_driver_sql(f"CREATE DATABASE {quoted_database_name}")
        database_created = True

        target_url = maintenance_url.set(database=database_name)
        alembic_config = _migration_config(target_url)
        script = ScriptDirectory.from_config(alembic_config)
        assert script.get_current_head() == "009"
        expected_parents = {
            "001": None,
            "002": "001",
            "003": "002",
            "004": "003",
            "005": "004",
            "006": "005",
            "007": "006",
            "008": "007",
            "009": "008",
        }
        for revision, expected_parent in expected_parents.items():
            assert script.get_revision(revision).down_revision == expected_parent

        # env.py accepts DATABASE_URL as an override; ensure this test uses its
        # generated disposable database URL from Alembic Config instead.
        monkeypatch.delenv("DATABASE_URL", raising=False)
        for revision in REVISIONS:
            command.upgrade(alembic_config, revision)
            migrated_engine = create_engine(target_url, poolclass=NullPool)
            assert _current_revision(migrated_engine) == revision
            migrated_engine.dispose()
            migrated_engine = None

        migrated_engine = create_engine(target_url, poolclass=NullPool)
        inspector = inspect(migrated_engine)
        tables = set(inspector.get_table_names())
        assert EXPECTED_TABLES <= tables

        attempt_columns = {
            column["name"] for column in inspector.get_columns("investigation_attempts")
        }
        assert {
            "id",
            "incident_id",
            "idempotency_record_id",
            "status",
            "provider_name",
            "model_name",
            "prompt_version",
            "investigation_id",
            "failure_category",
            "failure_message",
            "started_at",
            "completed_at",
        } <= attempt_columns

        idempotency_columns = {
            column["name"]
            for column in inspector.get_columns("investigation_idempotency_records")
        }
        assert {
            "id",
            "idempotency_key",
            "operation_type",
            "request_fingerprint",
            "execution_status",
            "result_reference",
            "result_snapshot",
            "attempt_reference",
            "expires_at",
        } <= idempotency_columns
        idempotency_uniques = inspector.get_unique_constraints(
            "investigation_idempotency_records"
        )
        assert any(
            set(constraint["column_names"]) == {"idempotency_key", "operation_type"}
            for constraint in idempotency_uniques
        )

        investigation_columns = {
            column["name"] for column in inspector.get_columns("investigations")
        }
        assert {
            "id",
            "incident_id",
            "provider_name",
            "model_name",
            "probable_root_cause",
            "confidence",
            "relevant_files",
            "potential_risks",
            "missing_information",
            "requires_human_review",
        } <= investigation_columns
        patch_columns = {
            column["name"] for column in inspector.get_columns("patch_proposals")
        }
        assert "prompt_version" in patch_columns
        assert {"permitted_paths"} <= patch_columns
        validation_columns = {
            column["name"] for column in inspector.get_columns("validation_runs")
        }
        assert "patch_fingerprint" in validation_columns
        patch_idempotency_columns = {
            column["name"]
            for column in inspector.get_columns("patch_generation_idempotency_records")
        }
        assert {
            "id",
            "idempotency_key",
            "operation_type",
            "request_fingerprint",
            "execution_status",
            "result_reference",
            "attempt_reference",
            "result_snapshot",
            "result_expires_at",
            "claim_token",
            "processing_lease_expires_at",
        } <= patch_idempotency_columns
        patch_idempotency_uniques = inspector.get_unique_constraints(
            "patch_generation_idempotency_records"
        )
        assert any(
            set(constraint["column_names"])
            == {"idempotency_key", "operation_type"}
            for constraint in patch_idempotency_uniques
        )
    finally:
        if migrated_engine is not None:
            migrated_engine.dispose()
        if database_created:
            with admin_engine.connect().execution_options(
                isolation_level="AUTOCOMMIT"
            ) as connection:
                connection.exec_driver_sql(
                    f"DROP DATABASE IF EXISTS {quoted_database_name} WITH (FORCE)"
                )
        admin_engine.dispose()
