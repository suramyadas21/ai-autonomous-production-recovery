"""Initial schema with all approved entities.

Revision ID: 001
Revises:
Create Date: 2026-11-14

Creates all tables with logical data ownership enforced at the repository level.
Single PostgreSQL instance with controlled table access per service.

Entities and ownership:
- incidents, incident_evidence → Core API
- investigations → AI Investigation Service
- patch_proposals, validation_runs → Patch and Validation Service
- approvals, recovery_executions, recovery_verifications,
  workflow_events, policy_decisions, incident_reports → Recovery Orchestrator
- audit_events → Audit Capability (shared)
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Enable pgcrypto for gen_random_uuid()
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")

    # ── Core API tables ──────────────────────────────────────────────────
    op.create_table(
        "incidents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("application_name", sa.String(255), nullable=False),
        sa.Column("environment", sa.String(100), nullable=False),
        sa.Column("error_type", sa.String(255), nullable=False),
        sa.Column("error_message", sa.Text, nullable=False),
        sa.Column("source", sa.String(50), nullable=False),
        sa.Column("status", sa.String(50), nullable=False, server_default="DETECTED"),
        sa.Column("execution_mode", sa.String(50), nullable=False, server_default="HUMAN_APPROVED"),
        sa.Column("correlation_id", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_incidents_status", "incidents", ["status"])
    op.create_index("ix_incidents_correlation_id", "incidents", ["correlation_id"])

    op.create_table(
        "incident_evidence",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("incident_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("incidents.id", ondelete="CASCADE"), nullable=False),
        sa.Column("evidence_type", sa.String(100), nullable=False),
        sa.Column("evidence_reference", sa.Text, nullable=False),
        sa.Column("evidence_metadata", postgresql.JSONB, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_incident_evidence_incident_id", "incident_evidence", ["incident_id"])

    # ── AI Investigation Service table ──────────────────────────────────
    op.create_table(
        "investigations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("incident_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("incidents.id"), nullable=False),
        sa.Column("provider_name", sa.String(100), nullable=False),
        sa.Column("model_name", sa.String(100), nullable=False),
        sa.Column("probable_root_cause", sa.Text, nullable=False),
        sa.Column("confidence", sa.Float, nullable=True),
        sa.Column("findings", postgresql.JSONB, nullable=True),
        sa.Column("recommendations", postgresql.JSONB, nullable=True),
        sa.Column("source_revision", sa.String(255), nullable=True),
        sa.Column("prompt_version", sa.String(50), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_investigations_incident_id", "investigations", ["incident_id"])

    # ── Patch and Validation Service tables ─────────────────────────────
    op.create_table(
        "patch_proposals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("incident_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("incidents.id"), nullable=False),
        sa.Column("investigation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("investigations.id"), nullable=False),
        sa.Column("version", sa.Integer, nullable=False, server_default="1"),
        sa.Column("source_revision", sa.String(255), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("patch_content", sa.Text, nullable=True),
        sa.Column("patch_storage_reference", sa.String(500), nullable=True),
        sa.Column("generation_status", sa.String(50), nullable=False, server_default="PENDING"),
        sa.Column("risk_level", sa.String(50), nullable=True),
        sa.Column("status", sa.String(50), nullable=False, server_default="GENERATING"),
        sa.Column("provider_name", sa.String(100), nullable=True),
        sa.Column("model_name", sa.String(100), nullable=True),
        sa.Column("parent_patch_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("patch_proposals.id"), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("incident_id", "version", name="uq_patch_incident_version"),
    )
    op.create_index("ix_patch_proposals_incident_id", "patch_proposals", ["incident_id"])

    op.create_table(
        "validation_runs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("patch_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("patch_proposals.id"), nullable=False),
        sa.Column("patch_version", sa.Integer, nullable=False),
        sa.Column("source_revision", sa.String(255), nullable=False),
        sa.Column("validation_status", sa.String(50), nullable=False),
        sa.Column("failure_category", sa.String(100), nullable=True),
        sa.Column("unit_test_results", postgresql.JSONB, nullable=True),
        sa.Column("integration_test_results", postgresql.JSONB, nullable=True),
        sa.Column("contract_test_results", postgresql.JSONB, nullable=True),
        sa.Column("security_check_results", postgresql.JSONB, nullable=True),
        sa.Column("failure_details", sa.Text, nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("abandoned_reason", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint(
            "validation_status != 'PASSED' OR failure_category IS NULL",
            name="ck_validation_passed_no_failure_category",
        ),
    )
    op.create_index("ix_validation_runs_patch_id", "validation_runs", ["patch_id"])

    # ── Recovery Orchestrator tables ─────────────────────────────────────
    op.create_table(
        "approvals",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("patch_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("patch_proposals.id"), nullable=False),
        sa.Column("patch_version", sa.Integer, nullable=False),
        sa.Column("validation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("validation_runs.id"), nullable=False),
        sa.Column("operator_id", sa.String(255), nullable=False),
        sa.Column("decision", sa.String(50), nullable=False),
        sa.Column("comments", sa.Text, nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_approvals_patch_id", "approvals", ["patch_id"])

    op.create_table(
        "recovery_executions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("incident_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("incidents.id"), nullable=False),
        sa.Column("patch_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("patch_proposals.id"), nullable=False),
        sa.Column("patch_version", sa.Integer, nullable=False),
        sa.Column("validation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("validation_runs.id"), nullable=False),
        sa.Column("approval_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("approvals.id"), nullable=True),
        sa.Column("execution_mode", sa.String(50), nullable=False),
        sa.Column("execution_status", sa.String(50), nullable=False),
        sa.Column("idempotency_key", sa.String(255), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.UniqueConstraint("idempotency_key", name="uq_execution_idempotency_key"),
    )
    op.create_index("ix_recovery_executions_incident_id", "recovery_executions", ["incident_id"])

    op.create_table(
        "recovery_verifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("execution_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("recovery_executions.id"), nullable=False),
        sa.Column("verification_status", sa.String(50), nullable=False),
        sa.Column("health_check_results", postgresql.JSONB, nullable=True),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "workflow_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("incident_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("incidents.id"), nullable=False),
        sa.Column("from_state", sa.String(50), nullable=True),
        sa.Column("to_state", sa.String(50), nullable=False),
        sa.Column("transition_id", sa.String(20), nullable=True),
        sa.Column("correlation_id", sa.String(100), nullable=True),
        sa.Column("reason", sa.Text, nullable=True),
        sa.Column("investigation_attempt_count", sa.Integer, nullable=True),
        sa.Column("patch_gen_attempt_count", sa.Integer, nullable=True),
        sa.Column("validation_attempt_count", sa.Integer, nullable=True),
        sa.Column("rework_attempt_count", sa.Integer, nullable=True),
        sa.Column("recovery_attempt_count", sa.Integer, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_workflow_events_incident_id", "workflow_events", ["incident_id"])

    op.create_table(
        "policy_decisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("incident_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("incidents.id"), nullable=False),
        sa.Column("patch_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("patch_proposals.id"), nullable=False),
        sa.Column("patch_version", sa.Integer, nullable=False),
        sa.Column("validation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("validation_runs.id"), nullable=False),
        sa.Column("source_revision", sa.String(255), nullable=False),
        sa.Column("policy_version", sa.String(50), nullable=False),
        sa.Column("risk_level", sa.String(50), nullable=False),
        sa.Column("decision", sa.String(50), nullable=False),
        sa.Column("reason", sa.Text, nullable=False),
        sa.Column("evaluation_results", postgresql.JSONB, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "incident_reports",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("incident_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("incidents.id"), nullable=False),
        sa.Column("report_status", sa.String(50), nullable=False),
        sa.Column("failure_category", sa.String(100), nullable=True),
        sa.Column("investigation_summary", sa.Text, nullable=True),
        sa.Column("patch_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("patch_proposals.id"), nullable=True),
        sa.Column("patch_version", sa.Integer, nullable=True),
        sa.Column("validation_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("validation_runs.id"), nullable=True),
        sa.Column("validation_outcome", sa.String(50), nullable=True),
        sa.Column("policy_decision_summary", sa.Text, nullable=True),
        sa.Column("approval_outcome", sa.String(50), nullable=True),
        sa.Column("execution_outcome", sa.String(50), nullable=True),
        sa.Column("rollback_outcome", sa.String(50), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )

    op.create_table(
        "audit_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("incident_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("incidents.id"), nullable=True),
        sa.Column("actor", sa.String(255), nullable=False),
        sa.Column("action", sa.String(255), nullable=False),
        sa.Column("outcome", sa.String(50), nullable=False),
        sa.Column("correlation_id", sa.String(100), nullable=True),
        sa.Column("details", postgresql.JSONB, nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_audit_events_incident_id", "audit_events", ["incident_id"])

    # ── Recovery Policy (Policy Engine Module) ──────────────────────────
    op.create_table(
        "recovery_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True, server_default=sa.text("gen_random_uuid()")),
        sa.Column("policy_version", sa.String(50), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("description", sa.Text, nullable=True),
        sa.Column("rules", postgresql.JSONB, nullable=True),
        sa.Column("is_active", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("created_by", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_index("ix_recovery_policies_is_active", "recovery_policies", ["is_active"])


def downgrade() -> None:
    op.drop_table("recovery_policies")
    op.drop_table("audit_events")
    op.drop_table("incident_reports")
    op.drop_table("policy_decisions")
    op.drop_table("workflow_events")
    op.drop_table("recovery_verifications")
    op.drop_table("recovery_executions")
    op.drop_table("approvals")
    op.drop_table("validation_runs")
    op.drop_table("patch_proposals")
    op.drop_table("investigations")
    op.drop_table("incident_evidence")
    op.drop_table("incidents")
