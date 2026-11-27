# Implementation Tasks — AI Autonomous Production Recovery Platform

## Implementation Principles

- Follow the approved `requirements.md` and `design.md`.
- Use Spec-Driven Development with Amazon Kiro.
- Generate implementation code through Kiro; do not manually write implementation code.
- Follow the approved hybrid architecture and service boundaries.
- Keep the initial implementation local using Docker Compose.
- Use Human-Approved Mode as the default.
- Autonomous Mode must be restricted to policy-authorized low-risk patches.
- AI-generated patches must always undergo independent validation.
- Do not connect to or modify real production systems.
- Record test results and coverage honestly. Do not claim tests have passed until they have been executed.

---

## Phase 1 — Project Foundation

### Task 1: Create Project Structure
- [ ] 1.1 Create the backend and frontend project structure.
- [ ] 1.2 Establish the approved service and module boundaries.
- [ ] 1.3 Create shared domain models and common contracts.
- [ ] 1.4 Configure environment-specific settings.
- [ ] 1.5 Add configuration validation and safe defaults.
- [ ] 1.6 Add `.env.example` with placeholders only.
- [ ] 1.7 Add Git ignore rules for secrets, generated files and local data.

### Task 2: Database and Persistence Foundation
- [ ] 2.1 Configure PostgreSQL for local development.
- [ ] 2.2 Create database schema and migrations.
- [ ] 2.3 Implement repository and persistence interfaces.
- [ ] 2.4 Establish logical data ownership for each service.
- [ ] 2.5 Implement transaction and concurrency safeguards.
- [ ] 2.6 Add database health checks and connection handling.

---

## Phase 2 — Core Services

### Task 3: Core API and Incident Registration
- [ ] 3.1 Implement versioned REST API endpoints under `/api/v1`.
- [ ] 3.2 Implement incident registration and retrieval.
- [ ] 3.3 Validate incoming incident data.
- [ ] 3.4 Implement authentication and role-based authorization.
- [ ] 3.5 Add request IDs and correlation IDs.
- [ ] 3.6 Implement standard API error responses.
- [ ] 3.7 Add API unit and contract tests.

### Task 4: AI Provider Abstraction and Investigation
- [ ] 4.1 Define the common AI provider interface.
- [ ] 4.2 Implement a deterministic mock provider for testing.
- [ ] 4.3 Implement the OpenAI provider adapter.
- [ ] 4.4 Keep provider configuration and credentials outside source code.
- [ ] 4.5 Implement the AI Investigation Service.
- [ ] 4.6 Collect and filter incident evidence.
- [ ] 4.7 Validate structured investigation responses.
- [ ] 4.8 Store investigation results and provider metadata.
- [ ] 4.9 Add investigation unit and integration tests.

---

## Phase 3 — AI Patch Generation and Validation

### Task 5: AI-Based Patch Generation
- [ ] 5.1 Implement the AI Patch Generation component within the Patch and Validation Service.
- [ ] 5.2 Accept investigation findings and source revision context.
- [ ] 5.3 Request a structured code diff from the configured AI provider.
- [ ] 5.4 Validate the generated diff format and referenced files.
- [ ] 5.5 Reject malformed, oversized or unsupported patches.
- [ ] 5.6 Store immutable patch versions and generation metadata.
- [ ] 5.7 Track patch-generation status.
- [ ] 5.8 Ensure AI-generated patches cannot directly execute or bypass policy controls.
- [ ] 5.9 Add patch-generation unit and integration tests.

### Task 6: Independent Patch Validation
- [ ] 6.1 Implement a disposable isolated validation workspace using the separate rootless Linux validation worker; never use the platform working tree.
- [ ] 6.2 Resolve the trusted `greenfield-demo` repository and immutable commit SHA from the configured local checkout; verify patch and persisted Investigation revision consistency, source commit integrity, and filtered snapshot digest.
- [ ] 6.3 Enforce the strict source exclusion/secret policy, persisted permitted-path allowlist, safe diff application, and trusted allowlisted commands.
- [ ] 6.4 Run applicable unit, integration and contract checks in the offline sandbox using pinned check profiles and resource/time limits.
- [ ] 6.5 Run configured security checks in the same isolated workspace; preserve bounded sanitized evidence and verify cleanup.
- [ ] 6.6 Generate a unique validation ID for each validation run.
- [ ] 6.7 Store validation results and supporting evidence.
- [ ] 6.8 Invalidate previous validation results when a patch changes.
- [ ] 6.9 Ensure validation failure prevents patch execution.
- [ ] 6.10 Implement substantive validation failure handling (T-12): classify failures caused by patch content (test failure, integrity check, security finding); set `validation_status` = FAILED and `failure_category` = SUBSTANTIVE; transition to VALIDATION_FAILED.
- [ ] 6.11 Implement one validation attempt per service dispatch; on a started infrastructure transient, persist ABANDONED / INFRASTRUCTURE_TRANSIENT and return a safe retryable result. Recovery Orchestrator Task 7.5 owns the durable counter, back-off, and redispatch with a new validation ID for the same patch ID/version.
- [ ] 6.12 Preserve all ABANDONED attempts and expose the safe exhaustion inputs. Recovery Orchestrator Task 7.5 owns T-40: when `validation_attempt_count == MAX_VALIDATION_ATTEMPTS`, transition the incident to FAILED with `failure_category` = VALIDATION_INFRASTRUCTURE_EXHAUSTED; do not classify the patch as substantively failed.
- [ ] 6.13 Ensure T-39 and T-40 never trigger T-12; infrastructure failures must not require patch regeneration.
- [ ] 6.14 Add validation unit and integration tests covering: substantive failure, infrastructure retry within limit, infrastructure exhaustion, and correct `failure_category` values.

---

## Phase 4 — Orchestration, Policy and Recovery

### Task 7: Recovery Orchestrator and Workflow
- [ ] 7.1 Implement the incident lifecycle state machine with all 39 approved transitions (T-01 through T-37, T-39, T-40). Enforce that only defined transitions are permitted; reject and audit invalid transitions.
- [ ] 7.2 Implement the five durable per-incident retry counters: `investigation_attempt_count`, `patch_gen_attempt_count`, `validation_attempt_count`, `rework_attempt_count`, `recovery_attempt_count`. Store counters in the workflow state record in PostgreSQL; apply check-before-increment semantics (initial attempt counts toward MAX); make all maximum values environment-configurable.
- [ ] 7.3 Implement investigation retry (T-04) and exhaustion (T-05) using `investigation_attempt_count`; apply exponential back-off with jitter.
- [ ] 7.4 Implement patch-generation retry (T-08) and exhaustion (T-09) using `patch_gen_attempt_count`; keep counter independent of investigation counter; reset on new patch version.
- [ ] 7.5 Implement validation infrastructure retry (T-39) and exhaustion (T-40) using `validation_attempt_count`; integrate with Task 6 implementation; reset on new validation cycle.
- [ ] 7.6 Implement rework paths (T-13, T-18, T-23) using shared `rework_attempt_count`; implement exhaustion exits (T-14, T-19, T-24); ensure T-33 increments only `recovery_attempt_count` and does not touch `rework_attempt_count`.
- [ ] 7.7 Implement post-rollback retry (T-33) and exhaustion (T-34) using `recovery_attempt_count`.
- [ ] 7.8 Implement operating mode lock: refuse operating mode change requests when any incident is in the APPROVED state; return a structured error; permit mode change only when no incident is in APPROVED.
- [ ] 7.9 Coordinate incident investigation.
- [ ] 7.10 Coordinate patch generation and independent validation.
- [ ] 7.11 Coordinate risk assessment and approval.
- [ ] 7.12 Coordinate controlled execution and recovery verification.
- [ ] 7.13 Handle workflow failures and invalid state transitions.
- [ ] 7.14 Persist workflow state and execution references, including all counter values, after every transition.
- [ ] 7.15 Add workflow unit and integration tests covering: all 39 transitions, counter increment and exhaustion, mode-lock enforcement, and infrastructure vs. substantive validation failure separation.

### Task 8: Risk and Policy Engine
- [ ] 8.1 Implement deterministic risk classification.
- [ ] 8.2 Define low, medium, high and critical risk categories.
- [ ] 8.3 Implement policy evaluation independently of AI-generated recommendations.
- [ ] 8.4 Require successful validation before execution eligibility.
- [ ] 8.5 Permit Autonomous Mode only for explicitly authorized low-risk patches.
- [ ] 8.6 Require authorized human review for medium-risk patches.
- [ ] 8.7 Block or escalate high-risk, critical, prohibited or uncertain patches.
- [ ] 8.8 Record policy version, risk decision and supporting evidence.
- [ ] 8.9 Fail safely when policy evaluation is unavailable.
- [ ] 8.10 Add policy and risk-engine tests.

### Task 9: Operating Modes and Human Approval
- [ ] 9.1 Implement Human-Approved Mode as the default.
- [ ] 9.2 Implement authorized administrator control of operating modes.
- [ ] 9.3 Implement operating mode lock: reject mode change requests when any incident is in the APPROVED state; return a structured error response; permit mode change only when no APPROVED incident exists. Record the refused attempt in the audit trail.
- [ ] 9.4 Implement approval and rejection endpoints.
- [ ] 9.5 Restrict approval to authorized approvers.
- [ ] 9.6 Bind approval to the exact patch version and validation ID.
- [ ] 9.7 Reject stale, revoked or mismatched approvals.
- [ ] 9.8 Require fresh validation and applicable approval after patch modification.
- [ ] 9.9 Record approval decisions and operator identity.
- [ ] 9.10 Add authorization, approval and mode-lock tests.

### Task 10: Controlled Execution and Recovery
- [ ] 10.1 Implement restricted patch execution in an isolated local workspace.
- [ ] 10.2 Recheck risk, policy, validation and approval requirements before execution.
- [ ] 10.3 Implement execution IDs and idempotency controls.
- [ ] 10.4 Capture source snapshots and execution evidence.
- [ ] 10.5 Implement recovery verification.
- [ ] 10.6 Implement rollback and controlled retry.
- [ ] 10.7 Handle uncertain execution outcomes through reconciliation.
- [ ] 10.8 Prevent reporting recovery until verification succeeds.
- [ ] 10.9 Escalate when rollback cannot be verified.
- [ ] 10.10 Add execution, rollback and recovery tests.

---

## Phase 5 — Audit, Reporting and User Interface

### Task 11: Audit, Observability and Reporting
- [ ] 11.1 Implement traceable audit events.
- [ ] 11.2 Record incident, investigation, patch and validation references.
- [ ] 11.3 Record policy decisions, approvals and execution outcomes.
- [ ] 11.4 Protect audit history from unauthorized modification.
- [ ] 11.5 Implement structured application logging.
- [ ] 11.6 Add health and readiness endpoints.
- [ ] 11.7 Implement incident recovery reports.
- [ ] 11.8 Add observability and audit tests.

### Task 12: Frontend Dashboard
- [ ] 12.1 Implement the incident dashboard.
- [ ] 12.2 Display incident lifecycle and investigation status.
- [ ] 12.3 Display patch-generation and validation status.
- [ ] 12.4 Display risk classification and policy decisions.
- [ ] 12.5 Display pending approval information for authorized users.
- [ ] 12.6 Display execution, rollback and recovery status.
- [ ] 12.7 Provide clear error and failure messages.
- [ ] 12.8 Keep sensitive credentials and approval tokens out of the frontend.
- [ ] 12.9 Add frontend unit and component tests.

---

## Phase 6 — Quality Assurance and Delivery

### Task 13: Comprehensive Testing and Quality Gates
- [ ] 13.1 Execute backend unit tests.
- [ ] 13.2 Execute frontend unit tests.
- [ ] 13.3 Achieve greater than 85% unit test coverage.
- [ ] 13.4 Execute service integration tests.
- [ ] 13.5 Execute API contract tests.
- [ ] 13.6 Execute authentication and authorization tests.
- [ ] 13.7 Test both Human-Approved and Autonomous operating modes.
- [ ] 13.8 Test malformed AI responses and provider failures.
- [ ] 13.9 Test stale patch versions and invalidated approvals.
- [ ] 13.10 Test idempotency, retries, timeouts and circuit-breaker behaviour.
- [ ] 13.11 Test rollback and uncertain execution reconciliation.
- [ ] 13.12 Execute end-to-end recovery workflow tests.
- [ ] 13.13 Generate and retain test and coverage reports.
- [ ] 13.14 Resolve critical defects before final demonstration.

### Task 14: Local Deployment and Documentation
- [ ] 14.1 Create Dockerfiles for the required application components.
- [ ] 14.2 Configure local Docker Compose deployment.
- [ ] 14.3 Configure PostgreSQL and application networking.
- [ ] 14.4 Verify startup, health checks and graceful shutdown.
- [ ] 14.5 Document prerequisites and environment configuration.
- [ ] 14.6 Document installation and startup instructions.
- [ ] 14.7 Document API usage and sample requests.
- [ ] 14.8 Document architecture, service boundaries and workflow.
- [ ] 14.9 Document security controls and operating modes.
- [ ] 14.10 Document known limitations and future AWS deployment mappings.

### Task 15: Final Validation and Submission Evidence
- [ ] 15.1 Verify implementation against approved requirements.
- [ ] 15.2 Verify implementation against the approved architecture.
- [ ] 15.3 Record any deviations from the approved design.
- [ ] 15.4 Confirm test and coverage results using actual execution evidence.
- [ ] 15.5 Prepare sample incident input and recovery output.
- [ ] 15.6 Prepare architecture and workflow diagrams.
- [ ] 15.7 Record a demonstration of the working local solution.
- [ ] 15.8 Prepare source code and setup documentation.
- [ ] 15.9 Prepare the final submission package.

---

## Implementation Dependencies

- Project foundation and database setup must precede service implementation.
- Core API and AI provider interfaces must be established before orchestration integration.
- Patch generation must precede independent patch validation integration.
- Validation and policy evaluation must be completed before controlled execution.
- Approval and operating-mode enforcement must be implemented before enabling execution.
- Audit and reporting must capture the complete recovery lifecycle.
- Frontend integration should use the finalized API contracts.
- Final quality gates and demonstration must be based on the integrated implementation.

## Completion Criteria

The implementation is considered complete only when:

1. The approved requirements are implemented and traceable.
2. The approved service boundaries and architecture are followed.
3. AI-based investigation and patch generation work through the configured provider.
4. Every generated patch is independently validated.
5. Human-Approved and policy-controlled Autonomous modes enforce their respective safeguards.
6. Execution, verification, rollback and audit workflows are demonstrable.
7. Unit coverage exceeds 85%, supported by actual reports.
8. Integration, contract, security and end-to-end tests have been executed.
9. Local deployment and setup documentation are complete.
10. A working demonstration and supporting submission evidence are available.

**Important:** Tasks must be completed and verified in dependency order. Do not mark a task complete based only on generated code or documentation; execute the relevant checks and retain evidence.
