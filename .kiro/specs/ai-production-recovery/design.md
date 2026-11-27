
# Design: AI Autonomous Production Recovery Platform

## 1. Architecture Overview

### 1.1 Purpose

The platform detects application incidents, investigates probable causes using AI, generates proposed code patches, independently validates changes, and coordinates controlled application recovery.

The platform supports:

- **Human-Approved Mode:** An authorized operator must approve a validated patch before application.
- **Autonomous Mode:** Only policy-authorized low-risk patches may be applied automatically after successful validation.

Human-Approved Mode is the default.

### 1.2 Architecture Principles

1. Spec-Driven Development: requirements and design are reviewed before code generation.
2. Service-Oriented Design: responsibilities are separated into defined service boundaries.
3. Cloud-Ready, Local-First: initial deployment runs locally without AWS dependencies.
4. AI Provider Independence: AI capabilities use replaceable provider interfaces.
5. Security by Design: authentication, authorization, secrets protection, and workspace isolation.
6. Safe Recovery: every patch must pass independent validation and policy checks.
7. Human Control: approval requirements and risk restrictions cannot be bypassed.
8. Observability: incidents, decisions, execution results, and recovery outcomes are traceable.

### 1.3 High-Level Components

- Frontend Dashboard: React, Vite and TypeScript.
- Core API Service: authentication, incident management, approvals and reporting APIs.
- Recovery Orchestrator: incident workflow, state transitions and recovery coordination.
- AI Investigation Service: incident evidence analysis and root-cause recommendations.
- Patch and Validation Service: AI patch generation, independent validation and isolated testing.
- Recovery Verification Module: recovery checks and rollback coordination within the Orchestrator.
- Policy and Risk Engine: risk classification and execution policy decisions within the Orchestrator.
- Persistence and Audit Layer: PostgreSQL-backed data persistence and audit records.

### 1.4 Logical Architecture

```mermaid
flowchart TD
    USER[Operator]
    UI[React Frontend Dashboard]
    API[Core API Service]
    ORCH[Recovery Orchestrator]
    AI[AI Investigation Service]
    PATCH[Patch and Validation Service - AI Generation and Independent Validation]
    POLICY[Policy and Risk Engine Module]
    VERIFY[Recovery Verification Module]
    DB[(PostgreSQL)]
    AUDIT[Audit and Reporting]

    USER --> UI
    UI --> API
    API --> ORCH

    ORCH --> AI
    AI --> ORCH

    ORCH --> PATCH
    PATCH --> ORCH

    ORCH --> POLICY
    POLICY --> ORCH

    ORCH --> VERIFY
    VERIFY --> ORCH

    API --> AUDIT
    ORCH --> AUDIT
    PATCH --> AUDIT
    AUDIT --> DB

    API -.-> DB
    ORCH -.-> DB
    PATCH -.-> DB
```

Database access shall be mediated through controlled persistence and repository interfaces. Each service shall access only its logically owned data.

The AI Patch Generation component is part of the Patch and Validation Service. It is not a separately deployed service.

### 1.5 Deployment Approach

The initial implementation uses Docker Compose and local infrastructure.

Future AWS options may include:

- Amazon ECS for backend hosting.
- Amazon S3 and CloudFront for frontend hosting.
- Amazon RDS for relational persistence.
- Amazon SQS and SNS for future messaging.
- AWS Secrets Manager for credentials.
- Amazon CloudWatch for monitoring.
- Amazon Bedrock as an alternative AI provider.

AWS deployment is outside the initial implementation scope.

## 2. Service Boundaries and Responsibilities

### 2.1 Service Decomposition

| Component | Deployment Boundary | Responsibilities |
|---|---|---|
| Frontend Dashboard | Independent application | User interface, incidents, approvals and reports |
| Core API | Independent service | Authentication, incident management, approvals and reporting APIs |
| Recovery Orchestrator | Independent service | Workflow, state transitions and recovery coordination |
| AI Investigation Service | Independent service | Evidence analysis and root-cause recommendations |
| Patch and Validation Service | Independent service | AI patch generation, independent validation and isolated testing |
| Policy and Risk Engine | Orchestrator module | Risk classification and policy evaluation |
| Recovery Verification | Orchestrator module | Health checks and rollback coordination |
| Persistence and Audit | Shared infrastructure capability | Data persistence, audit history and reports |

### 2.2 Frontend Dashboard

The frontend shall:

- Display incident lists and incident details.
- Display AI investigation findings.
- Display generated patch proposals and versions.
- Display validation and risk assessment results.
- Provide approval and rejection actions.
- Display execution progress, recovery status and reports.

The frontend shall never store backend secrets or AI provider credentials and shall not directly access PostgreSQL.

### 2.3 Core API Service

The Core API shall:

- Authenticate and authorize requests.
- Create and retrieve incidents.
- Expose incident workflow and status information.
- Accept approval and rejection decisions.
- Provide reporting and audit APIs.
- Validate request payloads and enforce API contracts.

### 2.4 Recovery Orchestrator

The Recovery Orchestrator shall:

- Coordinate the incident lifecycle.
- Manage workflow state transitions.
- Coordinate investigation, patch generation and validation.
- Enforce the selected operating mode.
- Coordinate policy evaluation and approval.
- Control recovery execution.
- Coordinate recovery verification, rollback and retries.
- Prevent duplicate execution.

### 2.5 AI Investigation Service

The AI Investigation Service shall:

- Receive structured incident evidence.
- Analyse errors, logs and relevant source context.
- Identify probable root causes.
- Recommend corrective actions.
- Return structured investigation findings and confidence information.
- Validate AI responses before returning results.

### 2.6 Patch and Validation Service

The service shall:

- Receive patch-generation requests from the Orchestrator.
- Coordinate with its AI Patch Generation component.
- Store generated patch versions and source revision information.
- Independently validate proposed changes.
- Run applicable unit, integration, contract and security tests.
- Execute validation in an isolated workspace.
- Return structured validation results and supporting evidence.

**Design boundary:** AI Patch Generation creates proposed code changes. The Patch and Validation Service independently validates them. It cannot approve patches or bypass policy, approval or execution safeguards.

### 2.7 Policy and Risk Engine

This module shall:

- Classify proposed changes by risk.
- Evaluate autonomous execution eligibility.
- Enforce configured risk policies.
- Block prohibited and high-risk changes.
- Record policy decisions and reasons.

### 2.8 Persistence and Audit

PostgreSQL shall store:

- Incidents and evidence references.
- Investigation results.
- Patch proposals and versions.
- Validation results.
- Approval decisions.
- Risk and policy decisions.
- Recovery verification results.
- Execution and rollback records.
- Reports and audit events.

### 2.9 Communication Principles

- Frontend communicates with Core API through REST.
- Core API coordinates workflow through the Recovery Orchestrator.
- Orchestrator communicates with AI Investigation and Patch and Validation services through defined contracts.
- Services use controlled repository interfaces for persistence.
- Requests include relevant identifiers and correlation IDs.
- REST is used for initial synchronous communication.
- External messaging is optional future evolution.

## 3. End-to-End Recovery Workflow

### 3.1 Incident Lifecycle

1. Incident detection.
2. Incident registration through Core API.
3. AI investigation by AI Investigation Service.
4. Root-cause analysis and structured findings.
5. AI patch generation by the Patch and Validation Service.
6. Independent patch validation.
7. Automated testing in an isolated workspace.
8. Risk classification and policy evaluation.
9. Operating-mode decision.
10. Controlled patch application, when permitted.
11. Recovery verification.
12. Rollback or retry when recovery fails.
13. Incident reporting and audit.

### 3.2 Autonomous Mode

1. Investigate the incident.
2. Generate an AI-proposed patch.
3. Independently validate the patch in an isolated workspace.
4. Evaluate risk and policy conditions.
5. Automatically apply only explicitly policy-authorized low-risk changes.
6. Require human review for medium-risk changes in the initial implementation.
7. Block and escalate high-risk, critical, uncertain or prohibited changes.
8. Verify recovery.
9. Roll back or retry if recovery fails.
10. Record every decision and action.

Autonomous Mode never bypasses validation or policy enforcement.

### 3.3 Human-Approved Mode

1. Investigate the incident.
2. Generate and independently validate a proposed patch.
3. Present the patch, risk assessment and validation evidence.
4. Allow an authorized operator to approve or reject the exact patch version.
5. Apply only after explicit approval.
6. Record rejection reasons and prevent application of rejected patches.
7. Revalidate and obtain fresh approval if the patch changes.
8. Verify recovery and generate the report.

### 3.4 Workflow State Management

The Orchestrator shall manage explicit states:

- DETECTED
- CREATED
- INVESTIGATING
- INVESTIGATION_COMPLETED
- PATCH_PREPARING
- PATCH_READY
- VALIDATING
- VALIDATION_PASSED
- VALIDATION_FAILED
- AWAITING_APPROVAL
- APPROVED
- REJECTED
- POLICY_BLOCKED
- APPLYING
- VERIFYING
- RECOVERED
- ROLLBACK_IN_PROGRESS
- ROLLED_BACK
- FAILED
- REPORTED

Only defined transitions are allowed. Invalid transitions shall be rejected and audited.

### 3.5 Failure Handling

The workflow shall handle:

- AI provider failures and timeouts.
- Invalid or incomplete AI responses.
- Patch generation and validation failures.
- Substantive validation failures (patch content fails one or more checks).
- Validation infrastructure failures (workspace setup, test runner or isolation environment unavailable).
- Policy rejection.
- Approval rejection.
- Execution failures.
- Recovery verification failures.
- Rollback failures.
- Duplicate requests and uncertain timeout outcomes.

Validation failures shall be classified into two distinct categories:

- **Substantive (T-12):** The patch content failed a mandatory check. The incident transitions to VALIDATION_FAILED. The operator may request a new patch version subject to the rework attempt limit.
- **Infrastructure transient (T-39/T-40):** The validation environment could not complete the attempt. The same patch version is retained. T-39 retries with a new validation ID. T-40 fires when the infrastructure retry limit is exhausted; the incident transitions to FAILED with `failure_category` = VALIDATION_INFRASTRUCTURE_EXHAUSTED without classifying the patch as substantively failed.

Infrastructure failures shall never trigger T-12 and shall never require patch regeneration.

### 3.6 Workflow Diagram

```mermaid
flowchart TD
    A[Detect Incident] --> B[Create Incident]
    B --> C[AI Investigation]
    C --> D[AI Patch Generation]
    D --> E[Independent Patch Validation]
    E -->|Failed| F[Record Failure]
    E -->|Passed| G[Run Automated Tests]
    G -->|Failed| F
    G -->|Passed| H[Risk Assessment]
    H -->|Blocked or High Risk| I[Escalate to Human]
    I --> J[Generate Report]
    H -->|Eligible| K{Operating Mode}
    K -->|Autonomous| L[Apply Policy Decision]
    K -->|Human Approved| M[Request Approval]
    M -->|Rejected| J
    M -->|Approved| N[Apply Patch]
    L --> N
    N --> O[Verify Recovery]
    O -->|Success| P[Recovered]
    O -->|Failure| Q[Rollback or Retry]
    Q --> J
    P --> J
    F --> J
```

> **Note:** This diagram is a high-level workflow overview. It does not reflect every state, transition or retry path. The authoritative definition of all 39 permitted state transitions, their guards, counters and outcomes is the numbered table in `docs/architecture-design.md` §3.4.1. For infrastructure retry and exhaustion paths (T-39, T-40), the operating-mode lock, and the five retry counters, refer to that document and to §7.3 of this specification.

## 4. API Contracts

### 4.1 API Design Principles

- REST APIs with JSON request and response bodies.
- Versioned endpoints under `/api/v1`.
- Authentication and authorization for protected operations.
- Consistent error response structures.
- Request IDs and correlation IDs for traceability.
- Idempotency keys for applicable state-changing operations.
- Validation of request fields and data types.

### 4.2 Incident APIs

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/v1/incidents` | Create an incident |
| GET | `/api/v1/incidents` | List incidents |
| GET | `/api/v1/incidents/{incident_id}` | Retrieve incident details |
| GET | `/api/v1/incidents/{incident_id}/status` | Retrieve workflow status |

### 4.3 Investigation API

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/v1/incidents/{incident_id}/investigations` | Initiate investigation |
| GET | `/api/v1/incidents/{incident_id}/investigations/{investigation_id}` | Retrieve investigation results |

### 4.4 Patch APIs

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/v1/incidents/{incident_id}/patches` | Initiate AI-based patch generation |
| GET | `/api/v1/incidents/{incident_id}/patches/{patch_id}` | Retrieve patch proposal and generation status |

Patch generation may be asynchronous. The initial response shall identify the generation status, and the client can retrieve the updated status through the GET endpoint.

### 4.5 Patch Proposal Contract

A patch-generation request shall contain:

- investigation_id
- source_revision
- source_context_reference

The backend shall verify that the investigation belongs to the incident and that the source revision is valid. In the Orchestrator patch-generation flow, Patch and Validation Service requires the persisted Investigation to contain a non-empty `source_revision` and requires an exact match with the revision in the patch request. Missing or mismatched persisted revisions are rejected before provider invocation or proposal creation; the Orchestrator forwards these checks to Patch and Validation so that the service-owned idempotency record can persist and replay the safe failure.

For the controlled demo, the trusted repository identity is `greenfield-demo`, meaning this platform's own Greenfield Git repository. The canonical checkout path is operator configuration and is never accepted from a caller. The source identity is the pair (`greenfield-demo`, full immutable Git commit SHA). The persisted Investigation revision and PatchProposal revision must be the same full commit SHA, the commit object must exist in the configured checkout, and it must be reachable from an operator-allowlisted demo ref. `source_context_reference` is not proof of repository identity or revision validity.

A trusted resolver shall read the committed tree at that SHA from the local checkout and materialize a filtered snapshot outside the checkout and its `.git` directory. It shall not use the working tree, modify the original checkout, create a worktree there, or use production repository credentials. If no commit SHA exists or the configured ref does not resolve to a valid commit, validation is blocked; there is no fallback to uncommitted files. The checkout inspected for this design update has no `HEAD` commit, so it cannot yet supply a validation snapshot.

The resolver applies a versioned exclusion policy before the snapshot reaches a sandbox: exclude `.git` and Git metadata; every `.env` file; credentials, secret and key material (including `.pem`, `.key`, `.p12`, `.pfx`, credential directories and cloud/SSH configuration); virtual environments (`.venv`, `venv`, `env`, `.tox`); dependency caches (`node_modules`, package caches); generated output (`dist`, `build`, coverage, bytecode/cache directories, logs, databases and temporary artifacts); and configured platform-specific sensitive or unnecessary paths. It scans the remaining snapshot for secret material. Any detected secret, unsafe archive path or symlink escape blocks validation. Required source or test files excluded by this policy also block validation rather than weakening the policy. The resolver records a digest of the filtered snapshot and the exclusion-policy version. The sandbox receives neither `.git` nor repository credentials.

The response shall include:

- patch_id
- patch_version
- source_revision
- generation_status
- status

Generation states shall include PENDING, IN_PROGRESS, COMPLETED and FAILED.

### 4.6 Validation Result Contract

The validation response shall include:

- patch_id
- patch_version
- validation_id
- source_revision
- validation_status
- failure_category (null, SUBSTANTIVE, or INFRASTRUCTURE_TRANSIENT; null when validation passed; VALIDATION_INFRASTRUCTURE_EXHAUSTED is not a ValidationRun value — exhaustion is determined by the Recovery Orchestrator; see §5.2 for value definitions)
- test results
- validation evidence
- failure details, where applicable
- repository identity and resolved commit SHA
- filtered source snapshot digest and exclusion-policy version

An API-level `BLOCKED` outcome is returned only when a prerequisite prevents a
validation attempt from starting (for example, the proposal is unavailable or
the persisted investigation/source revision cannot be verified). It has no
`ValidationRun`, validation ID, or persisted `validation_status`, and cannot
authorize approval or execution. Once an attempt starts, persisted statuses
remain exactly `PASSED`, `FAILED`, or `ABANDONED` as defined in §5.2. Each new
run also records a SHA-256 fingerprint of the exact patch ID, version, source
revision, and diff it evaluated; historical rows may have no fingerprint. A
completed run's evidence also identifies the trusted demo repository, resolved
commit SHA, filtered snapshot digest, exclusion-policy version, and sandbox
image/check-profile versions. New
proposals retain the generation request's permitted path names (not source
contents) so independent validation can enforce the same file boundary;
historical proposals without that allowlist are blocked before a run starts.

### 4.7 Approval API

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/v1/incidents/{incident_id}/approvals` | Submit approval or rejection |

The request shall identify the patch ID, patch version, validation ID, decision and comments.

The backend shall verify the approver's authorization and ensure that the validation applies to the exact patch version.

### 4.8 Recovery Execution API

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/v1/incidents/{incident_id}/executions` | Initiate permitted recovery execution |
| GET | `/api/v1/incidents/{incident_id}/executions/{execution_id}` | Retrieve execution status |

The request shall identify the incident, patch ID, patch version and validation ID.

The backend shall derive the operating mode and verify policy, risk, approval, validation and idempotency conditions.

### 4.9 Standard Error Response

The standard error response shall contain:

- error.code
- error.message
- request_id
- correlation_id

Error responses shall not expose secrets, credentials, internal stack traces or sensitive information.

### 4.10 Internal Service Contracts

Internal service contracts shall define:

- Request and response schemas.
- Required identifiers and version information.
- Authentication and service identity.
- Idempotency requirements.
- Timeout and retry behaviour.
- Standard error handling.
- Contract versioning.

## 5. Data Model and Database Design

### 5.1 Database Strategy

PostgreSQL shall be used for initial persistence.

The initial implementation may use one database instance with logical data ownership boundaries.

Services shall access persistent data through controlled repository interfaces. Direct cross-service table access is not permitted.

### 5.2 Core Entities

| Entity | Purpose |
|---|---|
| Incident | Stores incident details and lifecycle information |
| IncidentEvidence | Stores references to logs, error details, screenshots, and other evidence |
| Investigation | Stores AI investigation findings |
| InvestigationAttempt | AI Investigation-owned durable PROCESSING, SUCCEEDED or FAILED record for each provider attempt; successful attempts reference the resulting Investigation, and failure details contain only bounded categories and fixed safe messages |
| PatchProposal | Stores generated patch versions and source revision |
| ValidationRun | Stores independent results for an exact patch fingerprint and source snapshot, including ABANDONED infrastructure attempts |
| Approval | Stores approval or rejection decisions |
| RecoveryExecution | Stores patch application and rollback details |
| RecoveryVerification | Stores health-check results and recovery outcomes |
| WorkflowEvent | Records incident state transitions and workflow events |
| PolicyDecision | Stores risk evaluation and policy results |
| AuditEvent | Stores traceable platform activities |
| RecoveryPolicy | Stores configurable risk and execution policies |
| IncidentReport | Stores incident recovery summaries |
| IdempotencyRecord | Stores idempotency keys, request fingerprints and result snapshots for retryable operations |
| InvestigationIdempotencyRecord | AI Investigation-owned key, request fingerprint, execution status, safe replay snapshot/reference and expiry for investigation requests; distinct from Core API IdempotencyRecord |
| PatchGenerationIdempotencyRecord | Patch and Validation-owned patch-generation key, canonical fingerprint, claim token, PROCESSING lease, terminal result snapshot/reference and terminal-result expiry; distinct from Core API and AI Investigation idempotency records |

**IncidentReport fields:**
- report_id: UUID primary key
- incident_id: foreign key
- report_status
- failure_category: SUBSTANTIVE | VALIDATION_INFRASTRUCTURE_EXHAUSTED | null
- investigation_summary
- patch_id: foreign key, nullable
- patch_version: nullable
- validation_id: foreign key, nullable
- validation_outcome: nullable
- policy_decision_summary: nullable
- approval_outcome: nullable
- execution_outcome: nullable
- rollback_outcome: nullable
- generated_at

`failure_category` on IncidentReport is scoped to validation-related terminal failures only. `SUBSTANTIVE` is set when T-12 caused the terminal failure path that exhausted rework attempts. `VALIDATION_INFRASTRUCTURE_EXHAUSTED` is set by the Recovery Orchestrator when T-40 fires. `null` applies in all other cases: successful recovery (RECOVERED → REPORTED), authorized operator closures (REJECTED/POLICY_BLOCKED/ROLLED_BACK → REPORTED), and FAILED states reached by non-validation paths (investigation exhaustion, patch-generation exhaustion, rollback failure, recovery limit exhaustion). For those non-validation FAILED paths the terminal state transition and linked WorkflowEvent and AuditEvent records preserve the specific failure reason.

**ValidationRun status values:**

| Status | Meaning |
|---|---|
| PASSED | All mandatory validation checks passed |
| FAILED | One or more mandatory checks failed due to patch content (substantive failure) |
| ABANDONED | A started validation attempt ended without evaluating the patch because of an infrastructure transient. The Recovery Orchestrator then either dispatches a new attempt for the same patch/version or records infrastructure exhaustion; the patch was not substantively evaluated. |

**ValidationRun `failure_category` values** (set by the Patch and Validation Service; populated when status is FAILED or ABANDONED):

| Value | Meaning |
|---|---|
| SUBSTANTIVE | Patch content caused the failure (test failure, integrity check, security finding); set when T-12 fires |
| INFRASTRUCTURE_TRANSIENT | Validation environment could not complete; patch not evaluated; set when T-39 fires |

The Patch and Validation Service assigns only these two values. For a validation attempt that has started but cannot complete because of infrastructure, it records that attempt as `ABANDONED` / `INFRASTRUCTURE_TRANSIENT` and returns a safe retryable result. The Recovery Orchestrator owns `validation_attempt_count`, backoff, whether to dispatch another ValidationRun with a new ID for the same patch ID/version, and T-40 exhaustion. A run is therefore ABANDONED as the terminal record of its failed infrastructure attempt; it is retained whether the Orchestrator retries or exhausts the budget. `VALIDATION_INFRASTRUCTURE_EXHAUSTED` is never placed on a ValidationRun. When T-40 fires, the Recovery Orchestrator transitions the incident to FAILED and records that category at the incident/report level. Missing trusted repository identity, a nonexistent/mismatched commit, a detected secret, or an unconfigured isolation policy prevents an attempt from starting and returns API-level `BLOCKED` without a ValidationRun. A transient read/materialization or worker failure after an attempt is admitted is an infrastructure transient and is recorded ABANDONED.

**IdempotencyRecord fields:**
- idempotency_record_id: UUID primary key
- idempotency_key: String, not null
- operation_type: String, not null (e.g. CREATE_INCIDENT)
- request_fingerprint: String, not null (SHA-256 of the canonical request body)
- execution_status: PROCESSING | COMPLETED | CONFLICT
- result_reference: UUID, nullable (ID of the created resource, e.g. incident_id)
- result_snapshot: JSON, nullable (full response body for exact replay)
- expires_at: DateTime (UTC) — computed at insert as `now() + IDEMPOTENCY_RETENTION_SECONDS`
- created_at: DateTime (UTC)

**Unique constraint:** `(idempotency_key, operation_type)` enforced at the database level.

**Execution status lifecycle:**

1. `PROCESSING` — inserted atomically before any resource is created. Concurrent requests reading this status return 409.
2. `COMPLETED` — updated in the same transaction that creates the resource. `result_reference` and `result_snapshot` are populated. Repeated requests with the same key and identical fingerprint return the stored snapshot without creating a duplicate.
3. `CONFLICT` — recorded when the same key is used with a different fingerprint. Returns 409. The original COMPLETED record is preserved.

**Failure handling:** If the process terminates after PROCESSING is written but before COMPLETED is committed, the record remains PROCESSING. A subsequent request for the same key returns 409 with an instruction to use a new idempotency key. This prevents silent duplicate creation across process restarts.

**Retention:** `expires_at` is configurable via `IDEMPOTENCY_RETENTION_SECONDS` (default 86400 seconds). Expired records may be purged; a request with an expired key is treated as a fresh operation.

**Data ownership:** Core API (see architecture-design.md §13.4). RecoveryExecution stores its own idempotency key exclusively for recovery execution operations and must not be used for incident creation idempotency.

### 5.3 Entity Relationships

- One incident may have multiple investigations.
- One investigation may produce multiple patch proposals.
- One patch proposal may have multiple immutable versions.
- Each validation run references an exact patch version.
- An approval references an exact patch version and validation.
- A recovery execution references the exact patch version and validation.
- Approval may be absent for eligible Autonomous Mode executions.
- Audit events reference the relevant incident and operation.

### 5.4 Data Integrity

The database design shall enforce:

- Unique identifiers.
- Required foreign-key relationships.
- Patch version consistency.
- Source revision consistency.
- Validation and approval traceability.
- Execution references to exact patch versions.
- Appropriate constraints for operating mode and approval status.

### 5.5 Versioning and Concurrency

Patch versions shall be immutable.

A changed patch shall create a new version and require fresh validation. Approval must also be renewed where applicable.

Concurrent execution requests shall be controlled to prevent duplicate recovery operations.

### 5.6 Data Protection

- Secrets and credentials shall not be stored in plain-text logs.
- Sensitive AI prompts and outputs shall be protected.
- Relevant information shall be redacted before external AI requests.
- Database access shall follow least-privilege principles.
- Audit history shall be preserved.

### 5.7 Database Deployment

PostgreSQL shall initially run as a Docker Compose service.

Future deployment may use Amazon RDS and AWS Secrets Manager without introducing cloud-specific dependencies into core business logic.

## 6. Security, Authentication and Authorization

### 6.1 Security Principles

Security shall be enforced at API, service, persistence, AI integration and execution-workspace boundaries.

### 6.2 Authentication

The initial local implementation shall use configurable authentication.

The architecture shall allow future integration with an enterprise identity provider.

Service-to-service calls shall use authenticated service identities.

### 6.3 Role-Based Authorization

The platform shall distinguish:

- Administrator: manages configuration and operating mode.
- Approver: approves or rejects eligible patches.
- Operator: monitors incidents and recovery workflows.

Backend authorization shall enforce all role restrictions.

An operator shall not approve their own action unless separately authorized under the configured approval policy.

### 6.4 Operating Mode Security

- Human-Approved Mode is the default.
- Only an authorized administrator may change the operating mode.
- Autonomous execution must pass all policy checks.
- High-risk, critical and prohibited changes must not execute automatically.
- Emergency stop controls shall prevent further recovery execution.
- The operating mode must not be changed while any incident is in the APPROVED state. The platform shall refuse the mode-change request and return an error when any incident has a pending approval. The mode change is permitted only when no incident is currently in the APPROVED state.

### 6.5 Workspace Security

- Use isolated validation and execution workspaces.
- Restrict permitted file changes.
- Use allowlisted commands and trusted, versioned check profiles; patch content cannot select commands.
- Disable network access by default.
- Prevent access to unrelated files, the original checkout, `.git`, service credentials, production systems, and secrets.
- Run each validation in a disposable rootless Linux container managed by a separate worker and dedicated rootless engine/VM. The Patch and Validation API shall not receive a host container-engine socket.
- Run as non-root with a read-only container root, dropped capabilities, no-new-privileges, and configured CPU, memory, process, disk, and wall-clock limits. Only the isolated workspace is writable.
- Keep runner binaries and control files outside the writable workspace. Reject symlinks and archive paths that escape the workspace.
- Preserve evidence needed for audit and rollback.

The Greenfield demo source resolver operates only on the configured local Git object store, using read-only Git operations to verify and export an allowlisted commit. It materializes the filtered snapshot outside the original checkout. The patch diff is applied only to a copy inside the disposable sandbox. No validation command runs on the host. Worker images and check profiles are pinned; dependencies are preloaded because sandbox networking is disabled. If source integrity, isolation, limits, secret exclusion, evidence handling, or workspace cleanup cannot be guaranteed, validation cannot return PASSED.

### 6.6 Secrets Management

Credentials shall be supplied through secure environment-based configuration.

Secrets shall not be committed to source control or exposed to frontend code.

Future cloud deployment may use AWS Secrets Manager.

### 6.7 API Security

The backend shall enforce authorization for patch generation, validation, approval and execution operations.

Frontend visibility or disabled buttons shall not be treated as security controls.

### 6.8 Audit Security

Important security and recovery activities shall be recorded.

Audit records shall be append-only from the application perspective and protected against unauthorized modification.

### 6.9 Local and Future Cloud Security

The local implementation shall use secure configuration and restricted service permissions.

Future AWS deployment shall use appropriate cloud identity, secrets and network controls.

## 7. Resilience, Reliability and Fault Handling

### 7.1 Resilience Objectives

The platform shall handle transient failures without bypassing security, validation or recovery controls.

### 7.2 Timeouts

External AI provider and service calls shall use configurable timeouts.

An uncertain execution timeout shall be treated as an unknown outcome until reconciled.

### 7.3 Retry Strategy

Retries shall be bounded and shall recheck current workflow state, patch version, validation, policy and approval before proceeding. The Patch and Validation Service performs one validation attempt per dispatch. The Recovery Orchestrator owns the durable per-incident retry counter, backoff and redispatch decisions; an infrastructure result never causes patch regeneration or a substantive failure.

**Retry counters:**

The platform shall maintain five durable, per-incident retry counters. All maximum values shall be environment-configurable.

| Counter | Governed transitions | Reset trigger |
|---|---|---|
| `investigation_attempt_count` | T-04 (retry), T-05 (exhaustion) | Never reset |
| `patch_gen_attempt_count` | T-08 (retry), T-09 (exhaustion) | Reset to 0 when a new patch version is initiated (T-13, T-18, T-23, T-33) |
| `validation_attempt_count` | T-39 (infrastructure retry), T-40 (infrastructure exhaustion) | Reset to 0 when a new validation cycle is initiated (T-10, T-13) |
| `rework_attempt_count` | T-13, T-18, T-23 (rework entries); T-14, T-19, T-24 (exhaustion exits) | Never reset; shared across validation, policy and rejection rework paths |
| `recovery_attempt_count` | T-33 (post-rollback retry), T-34 (exhaustion) | Never reset |

**Counter increment rule (check-before-increment):**

Every attempt dispatch, including the initial attempt, shall increment the relevant counter atomically in the same durable write as the state transition. The retry guard shall check `current_count < MAX_*` before dispatching. The exhaustion transition fires when `current_count == MAX_*`. Total attempts shall never exceed the configured maximum.

**Counter independence:**

- `investigation_attempt_count` and `patch_gen_attempt_count` are independent.
- T-33 increments only `recovery_attempt_count`. It does not increment `rework_attempt_count`. Post-rollback retries and operator rework decisions are governed by separate limits.

### 7.4 Circuit Breaker

Applicable external provider calls shall use circuit-breaker protection.

The circuit breaker shall support CLOSED, OPEN and HALF-OPEN states, with bounded recovery attempts and transition logging.

### 7.5 Idempotency

State-changing operations shall use idempotency controls.

The platform shall:

- Record operation type and request fingerprint.
- Return the existing result for a repeated identical request.
- Reject reuse of an idempotency key with a different payload.
- Prevent concurrent duplicate execution.
- Retain operation status and results for reconciliation.

Idempotency for Core API operations (such as incident creation) shall be persisted in the IdempotencyRecord entity (design.md §5.2, architecture-design.md §5.4). The unique database constraint on `(idempotency_key, operation_type)` prevents concurrent requests from both inserting a record. The execution_status lifecycle (PROCESSING → COMPLETED; or CONFLICT on fingerprint mismatch) ensures that a process restart cannot cause silent duplicate creation. See architecture-design.md §7.5 for the full lifecycle definition and failure-handling rules.

AI Investigation uses its own InvestigationIdempotencyRecord and InvestigationAttempt repository. A repeated key with an identical successful request replays the stored success; an identical failed request replays the stored safe failure; a different fingerprint returns HTTP 409. A new key starts a new attempt. Workflow retry decisions and counters remain Recovery Orchestrator responsibilities.

The AI idempotency record transitions through PROCESSING, COMPLETED or FAILED. An attempt is durably inserted as PROCESSING before provider invocation, then updated to SUCCEEDED with its Investigation relationship or FAILED with a bounded failure category and fixed safe message. Provider/model/prompt metadata and timestamps are retained when available. Failure details exclude raw provider responses, exception text, credentials and unredacted evidence. Reclaiming an expired idempotency claim preserves prior InvestigationAttempt rows; a crash may leave a PROCESSING attempt for later reconciliation. Claim reclamation never overwrites or deletes attempt history.

Patch generation uses a Patch and Validation-owned PatchGenerationIdempotencyRecord. The canonical fingerprint covers the incident, investigation, source revision, source context and findings. New PROCESSING claims are inserted under the unique `(idempotency_key, operation_type)` constraint before provider invocation. `claim_token` fences every attempt attachment and terminal update; a request whose token no longer matches cannot write a proposal result or failure over a newer owner. Terminal COMPLETED and FAILED results use `result_expires_at` for replay retention. Expired terminal claims may be reclaimed for the same fingerprint only; prior PatchProposal versions remain immutable and available in version history. A different fingerprint remains a conflict even after expiry.

The PROCESSING state uses a separate `processing_lease_expires_at`; terminal-result retention never expires an active processing claim. The effective lease is at least the configured provider timeout multiplied by the configured retry count plus one, with a 60-second allowance, and at least the configured Patch generation lease. A request may reclaim a PROCESSING claim after lease expiry only while `attempt_reference` is null. Patch and Validation atomically attaches and commits the proposal attempt before invoking the provider; once an attempt is attached, lease expiry alone cannot establish that an external provider call stopped, so the claim remains locked for explicit reconciliation. This conservative rule prevents a second provider invocation while an earlier one may still be active. Reclaimable pre-provider claims use an atomic compare-and-set and receive a new claim token. Attempt attachment and terminal updates require the current token and an unexpired lease; an old request cannot invoke the provider after losing ownership or overwrite a newer result. Legacy PROCESSING records without a lease remain locked for explicit reconciliation; migration does not infer that their workers stopped. Provider calls must honor their configured timeout/retry bounds. Reclaimed claims preserve prior PatchProposal rows; proposal history is not deleted or overwritten.

### 7.6 Rollback

Rollback shall reference the exact execution and patch version.

Rollback operations shall be idempotent and record original state and recovery evidence.

If rollback cannot be verified, manual intervention shall be required.

### 7.7 Workflow Reconciliation

The Orchestrator shall reconcile service execution records and resume only from a confirmed workflow state.

An unresolved execution shall not be marked as recovered.

### 7.8 Monitoring and Observability

The platform shall provide:

- Structured logs.
- Correlation IDs.
- Health and readiness endpoints.
- Relevant workflow and execution metrics.
- Failure and retry records.
- Audit events.

### 7.9 Cloud Compatibility

Future AWS deployment may use CloudWatch and other managed services for monitoring and operational resilience.

## 8. AI Integration and Provider Architecture

### 8.1 AI Integration Objectives

AI shall support incident investigation and proposed patch generation.

AI-generated findings and patches shall be treated as recommendations and untrusted output until independently validated.

### 8.2 Provider Abstraction

A common provider interface shall support:

- AI investigation.
- AI patch generation.
- Structured response handling.
- Provider-specific error mapping.
- Configurable provider and model selection.

The initial genuine AI provider shall be OpenAI. A deterministic mock provider shall support automated tests. Amazon Bedrock may be introduced as a future provider.

### 8.3 Investigation Flow

1. Recovery Orchestrator retrieves incident details and evidence from Core API through its authenticated API.
2. Recovery Orchestrator maps the response to the AI Investigation request contract, including incident context, evidence references/metadata and source revision.
3. Recovery Orchestrator sends structured context and evidence to AI Investigation with request ID, correlation ID and caller-supplied idempotency key, using its dedicated service credential.
4. AI Investigation sanitizes and size-limits evidence, selects the configured provider, and persists a PROCESSING attempt before provider invocation.
5. The provider analyses the evidence; AI Investigation validates the response and records SUCCEEDED with the resulting Investigation or records a safe FAILED attempt.
6. AI Investigation returns validated findings or a safe error. Its own idempotency record replays identical success/failure results and rejects a changed request fingerprint with HTTP 409.
7. Orchestrator proceeds according to workflow policy and remains responsible for workflow retries and retry counters.

### 8.4 Investigation Input

Potential inputs include:

- Incident ID.
- Application and environment details.
- Error type and error message.
- Relevant logs and stack traces.
- Relevant source-code context.
- Reproduction information.
- Previous findings, where applicable.

Secrets and unrelated personal information shall be excluded or redacted.

### 8.5 Investigation Output

The expected structured output includes:

- Probable root cause.
- Supporting findings.
- Recommended corrective actions.
- Relevant files or components.
- Confidence assessment.
- Potential risks.
- Missing evidence or further investigation requirements.

AI findings shall not be treated as proof of correctness.

### 8.6 AI Patch Generation Flow

1. Orchestrator provides investigation findings and relevant source context.
2. AI Patch Generation component constructs a structured generation request.
3. The configured AI provider generates a proposed code diff.
4. The component validates the output format and source revision.
5. The patch is stored with its version and incident references.
6. The Patch and Validation Service independently validates the generated patch.
7. Validation evidence is returned to the Orchestrator.

AI generation shall never directly apply or approve a patch.

### 8.7 Model and Prompt Configuration

Provider, model name, timeouts and relevant parameters shall be configurable.

Prompts shall require structured responses, treat incident evidence as untrusted input, avoid exposing secrets and request explicit uncertainty when evidence is insufficient.

Prompt and model versions shall be recorded where applicable.

### 8.8 AI Safety and Reliability

- Validate all AI responses.
- Reject malformed or incomplete outputs.
- Apply request limits and timeouts.
- Use retry and circuit-breaker protection.
- Record provider and model metadata.
- Do not treat confidence scores as guaranteed probabilities.
- Require independent validation and policy evaluation.
- Prevent AI from approving its own proposed changes.

### 8.9 Local and Future Cloud Compatibility

Initial implementation:

- OpenAI provider through secure configuration.
- Mock provider for automated tests.
- Provider abstraction separated from business logic.

Future option:

- Amazon Bedrock as an alternative provider.
- AWS Secrets Manager for credentials.
- CloudWatch for provider monitoring.

## 9. Testing Strategy and Quality Gates

### 9.1 Testing Objectives

Testing shall demonstrate functional correctness, service integration, security, resilience and safe recovery in both operating modes.

### 9.2 Unit Testing

Unit tests shall cover:

- Incident lifecycle and state transitions.
- AI provider interface and response validation.
- Investigation result processing.
- Patch generation and validation.
- Risk classification and policy decisions.
- Approval and authorization rules.
- Retry, timeout and circuit-breaker behaviour.
- Idempotency and duplicate requests.
- Recovery verification and rollback.
- Report generation.

**Acceptance target: greater than 85% unit test line coverage.**

Coverage reports shall be generated and retained.

### 9.3 Integration Testing

Integration tests shall cover:

- Core API to Recovery Orchestrator.
- Orchestrator to AI Investigation Service.
- Orchestrator to Patch and Validation Service.
- Service interactions with PostgreSQL.
- Authentication and authorization.
- Complete incident lifecycle.
- Autonomous and Human-Approved workflows.
- Recovery verification and rollback.

### 9.4 API Contract Testing

Contract tests shall validate:

- Request and response structures.
- Required and optional fields.
- Data types and constraints.
- Authentication requirements.
- Error response formats.
- API version compatibility.
- Invalid payload handling.

### 9.5 AI Integration Testing

AI tests shall cover:

- OpenAI provider connectivity.
- Structured response validation.
- Malformed AI responses.
- Missing evidence and uncertain findings.
- Provider timeout and rate-limit handling.
- Provider unavailability and circuit-breaker behaviour.
- Prompt-injection attempts in incident evidence.
- Deterministic mock provider behaviour.

External AI tests may be separated from normal automated tests.

### 9.6 Security Testing

Security tests shall cover:

- Authentication and authorization.
- Role restrictions.
- Secret handling and redaction.
- Workspace isolation.
- Path traversal protection.
- Restricted patch application.
- Approval enforcement.
- Risk policy enforcement.
- Duplicate execution protection.
- Input validation.

### 9.7 End-to-End Testing

Required scenarios:

1. Successful Human-Approved recovery.
2. Successful policy-authorized low-risk Autonomous recovery.
3. High-risk patch blocked by policy.
4. Patch rejected after failed validation.
5. Operator rejects a patch.
6. AI provider becomes unavailable.
7. Recovery verification fails and rollback is attempted.
8. Duplicate recovery request is handled safely.
9. Recovery report is generated.

### 9.8 Frontend Testing

Frontend tests shall cover incident views, investigation findings, validation results, approval screens, autonomous execution status, recovery progress, error states and reports.

### 9.9 Continuous Integration Quality Gates

The implementation pipeline shall enforce:

- Dependency installation.
- Formatting and linting.
- Backend and frontend unit tests.
- Unit coverage greater than 85%.
- Integration tests.
- API contract tests.
- Security checks.
- Successful production build.

Failed mandatory quality gates shall prevent release readiness.

### 9.10 Test Evidence

Submission evidence shall include actual test execution reports, coverage reports, integration and contract test results, security test results, end-to-end evidence and known limitations.

Test results shall not be fabricated.

## 10. Local Deployment and Infrastructure Design

### 10.1 Deployment Objectives

The initial implementation shall run locally and support repeatable deployment without mandatory AWS infrastructure.

### 10.2 Deployment Components

- React/Vite frontend.
- Core API.
- Recovery Orchestrator.
- AI Investigation Service.
- Patch and Validation Service.
- PostgreSQL.
- Controlled local recovery workspace.

AI Patch Generation remains a logical component inside the Patch and Validation Service.

### 10.3 Docker Compose

Docker Compose shall manage local service startup, networking, configuration, health checks and dependencies.

Services shall support readiness checks and graceful shutdown.

### 10.4 Configuration

Configuration shall use environment-based settings.

Missing required credentials shall be reported safely. Mock provider execution shall not require real AI credentials.

### 10.5 Network Security

Only required service ports shall be exposed.

Internal services shall use authenticated communication and restricted network access.

### 10.6 Health and Readiness

Services shall expose appropriate health and readiness endpoints.

Readiness shall consider required dependencies. Shutdown shall preserve important execution and audit state.

### 10.7 AWS Mapping

Future mappings may include:

| Capability | AWS Option |
|---|---|
| Frontend hosting | S3 and CloudFront |
| Backend hosting | ECS |
| Relational database | RDS |
| Object storage | S3 |
| Messaging | SQS and SNS |
| Secrets | Secrets Manager |
| Monitoring | CloudWatch |
| AI provider | Bedrock |

### 10.8 Infrastructure Abstractions

Storage, messaging and workspace interactions shall use replaceable interfaces where appropriate.

The initial local implementation shall not require AWS credentials.

### 10.9 Deployment Acceptance

The local deployment shall demonstrate both operating modes, AI provider configuration, patch generation and validation, recovery workflow, failure handling and reporting.

## 11. Risk Classification and Recovery Policy

### 11.1 Risk Evaluation

The Policy and Risk Engine shall evaluate proposed changes using configured rules, affected files, change scope, validation evidence and available context.

### 11.2 Risk Categories

| Risk | Execution Policy |
|---|---|
| Low | May execute autonomously only when explicitly permitted by policy and validation succeeds |
| Medium | Requires authorized human review in the initial implementation |
| High | Block automatic execution and escalate |
| Critical | Block execution and escalate |
| Prohibited | Reject the proposed change |

Uncertain risk classifications shall fail closed.

### 11.3 Policy Evaluation Evidence

Policy decisions shall reference the patch ID, patch version, source revision, validation ID and applicable policy version.

### 11.4 Operating Mode Enforcement

Autonomous Mode shall permit only explicitly policy-authorized low-risk changes.

Human-Approved Mode shall require authorized approval for application.

Neither mode shall bypass validation or security controls.

### 11.5 Audit and Policy Failure

Policy decisions shall record classification, policy version, decision, reason and relevant evidence.

If policy evaluation is unavailable or inconclusive, execution shall be blocked.

### 11.6 Policy Evolution

Policy rules shall be configurable and versioned.

Changes to policy shall be restricted to authorized administrators and recorded in the audit trail.

## 12. Patch Generation, Isolation and Execution Design

### 12.1 Patch Generation

The AI Patch Generation component shall receive investigation findings and relevant source context and request a proposed code diff from the configured provider.

### 12.2 Patch Integrity

Each patch shall reference:

- Incident ID.
- Investigation ID.
- Patch ID and version.
- Source revision.
- Provider and model metadata where applicable.

Invalid paths, malformed diffs and prohibited file changes shall be rejected.

Failed generation shall not produce an executable patch.

### 12.3 Independent Validation

Each validation shall reference a unique validation ID and the exact patch version and source revision.

Validation shall verify patch integrity, file scope and applicable automated tests.

A modified patch shall require a new validation run.

### 12.4 Workspace Isolation

Validation uses the `greenfield-demo` repository identity and a full commit SHA resolved from the configured local Greenfield checkout. The resolver exports only the committed tree, applies the versioned exclusions in §4.5, scans for secrets, and records a digest for the filtered snapshot. It does not read uncommitted working-tree content or modify the original checkout. No snapshot or commit identity supplied solely by a caller is trusted.

Each validation receives a disposable workspace derived from that exact filtered snapshot. The proposed diff is applied only inside the workspace and only to the persisted permitted-path allowlist. Validation and execution shall use separate controlled workspaces; validation has no access to the execution workspace. The rootless Linux sandbox runs in a separate worker/engine boundary, with no credentials, no host socket, and no network by default. Logs and bounded sanitized evidence are preserved before cleanup; cleanup must be verified before a run can be PASSED.

Validation shall not have access to the execution workspace.

Network access shall be disabled by default. Logs and evidence shall be preserved before workspace cleanup.

### 12.5 Execution Eligibility

Before execution, the Orchestrator shall recheck:

- Current operating mode.
- Current risk and policy decision.
- Exact patch version.
- Successful validation.
- Required approval, where applicable.
- Approval validity and revocation status.
- Source revision consistency.

Missing or stale evidence shall prevent execution.

### 12.6 Execution and Recovery

Each execution shall have a unique execution ID and idempotency protection.

Uncertain timeout outcomes shall be reconciled before another execution is attempted.

The platform shall preserve required snapshots and evidence. Recovery shall not be marked successful while execution or rollback remains uncertain.

### 12.7 Execution Security

Execution shall use a restricted identity, permitted commands and controlled file access.

Secrets shall not be exposed to the patch execution process.

An emergency stop shall prevent further execution.

### 12.8 Patch Version History

Patch versions shall be immutable and linked to their parent versions where applicable.

Historical validation, approval, rejection, execution and rollback evidence shall be retained.

### 12.9 Initial Scope

Patch generation, validation and execution shall operate only against a controlled local demonstration target.

Direct production recovery is outside the initial implementation scope.

## 13. Service Communication and Data Ownership

### 13.1 Communication Approach

The initial implementation shall use REST APIs for synchronous communication between independently deployable services.

### 13.2 Service Communication Matrix

| Source | Target | Interaction |
|---|---|---|
| Frontend | Core API | Submit and retrieve incidents |
| Core API | Recovery Orchestrator | Initiate and retrieve workflows |
| Recovery Orchestrator | Core API | Retrieve incident details and evidence through the Core API |
| Recovery Orchestrator | AI Investigation Service | Send structured incident context and evidence for investigation |
| AI Investigation Service | Recovery Orchestrator | Return findings and provider metadata |
| Recovery Orchestrator | Patch and Validation Service | Request patch generation and independent validation |
| Patch and Validation Service | Recovery Orchestrator | Return patch proposals, generation status and validation results |

The Policy and Risk Engine and Recovery Verification are internal modules of the Recovery Orchestrator.

For investigation dispatch, the Recovery Orchestrator authenticates to Core API with its dedicated service credential, maps returned incident details and evidence into the AI Investigation request, then authenticates to AI Investigation with its dedicated service key. Request ID, correlation ID and caller-supplied idempotency key are propagated. AI Investigation validates, sanitizes and size-limits evidence, calls the configured provider, validates the response, and persists its attempt and idempotency result. It has no direct Core API client or database access. Workflow retry decisions and retry counters remain Recovery Orchestrator responsibilities.

AI Patch Generation is an internal component of the Patch and Validation Service.

### 13.3 Contract and Error Handling

Service communication shall use defined request and response schemas, explicit identifiers, correlation IDs, timeouts and consistent error handling.

### 13.4 Data Ownership

| Component | Data Ownership |
|---|---|
| Core API | Incident registration and metadata |
| Recovery Orchestrator | Workflow state, execution decisions and recovery coordination |
| AI Investigation Service | Investigation results, provider metadata, InvestigationAttempt history and AI-owned investigation idempotency records |
| Patch and Validation Service | Patch versions, generation metadata and validation results |
| Recovery Orchestrator - Policy Engine Module | Risk policies and policy evaluation records |
| Recovery Orchestrator - Recovery Verification Module | Recovery verification results |
| Audit Capability | Audit events and traceable activity records |

Services shall access data through controlled persistence interfaces and shall not directly access another service's tables.

### 13.5 Persistence Strategy

PostgreSQL shall be used as the shared database infrastructure in the initial local implementation.

Logical data ownership shall be maintained through repository and service interfaces.

### 13.6 Audit Traceability

Audit events shall preserve the history of incident transitions, investigation, patch generation, validation, policy decisions, approvals, execution, rollback and verification.

Records shall be traceable to the incident, operation, identity and timestamp.

### 13.7 Initial Implementation and Future Evolution

The initial implementation shall use:

- PostgreSQL through Docker Compose.
- REST for synchronous service communication.
- Logical service data ownership.
- No mandatory external message broker.

Future evolution may introduce independent databases, messaging and managed cloud persistence where justified.

## 14. Architecture Decisions, Assumptions and Design Approval

### 14.1 Key Architecture Decisions

| Decision ID | Area | Decision |
|---|---|---|
| ADR-001 | Architecture Style | Hybrid architecture with selected independently deployable services |
| ADR-002 | Backend | Python with FastAPI |
| ADR-003 | Frontend | React with Vite and TypeScript |
| ADR-004 | Database | PostgreSQL |
| ADR-005 | AI Provider | OpenAI through provider abstraction |
| ADR-006 | Patch Generation | AI-generated code patches |
| ADR-007 | Patch Validation | Independent validation by Patch and Validation Service |
| ADR-008 | Deployment | Docker Compose for initial local implementation |
| ADR-009 | Recovery Safety | Controlled workspace, risk evaluation and rollback |
| ADR-010 | Execution Modes | Autonomous Mode and Human-Approved Mode |
| ADR-011 | Service Communication | REST APIs for initial implementation |
| ADR-012 | Cloud Strategy | Cloud-ready, local-first architecture |
| ADR-013 | Development Method | Kiro Spec-Driven Development |
| ADR-014 | Policy Enforcement | Deterministic policy decisions independent of AI output |
| ADR-015 | Testing | Automated testing with greater than 85% unit test line coverage |

### 14.2 Assumptions

- Initial implementation is a local demonstration.
- OpenAI API access will be available through secure configuration.
- A controlled demo application will be the recovery target.
- Real production systems will not be directly modified.
- Human-Approved Mode is the default.
- Autonomous Mode is restricted by risk policies.
- All AI-generated patches undergo independent validation.
- PostgreSQL and Docker Compose are used initially.
- Future cloud deployment may use AWS-compatible services.
- Kiro generates implementation code from reviewed specifications.

### 14.3 Explicit De-scopes

- Direct recovery of real production applications.
- Automatic modification of external production infrastructure.
- Unrestricted shell, filesystem or network access.
- Production-grade enterprise identity provider integration.
- Mandatory cloud deployment.
- Mandatory external message broker deployment.
- Fully autonomous execution of high-risk or critical changes.

### 14.4 Design Approval Gate

The approved BRD and Architecture Design Document form the baseline for implementation.

Kiro specifications and tasks shall be reviewed before code generation.

Material changes to approved requirements, architecture, APIs, data models or security controls shall be documented and reviewed before affected implementation is generated or changed.

### 14.5 Kiro Specification Alignment

Kiro specifications shall cover:

- Functional and non-functional requirements.
- Service boundaries and responsibilities.
- API contracts.
- Database entities and relationships.
- AI investigation and patch generation.
- Independent patch validation.
- Risk classification and execution policies.
- Authentication and authorization.
- Resilience, retries and circuit breakers.
- Idempotency and rollback.
- Unit, integration, contract and security testing.
- Local deployment and configuration.

Generated implementation shall be verified against the approved requirements and design.

### 14.6 Design Approval Record

| Review Item | Details |
|---|---|
| Document | Architecture and Design Document |
| Version | 1.0 |
| Review Status | Approved |
| Reviewed By | Practice Manager / Reviewer |
| Review Date | To be recorded |
| Approval Status | Approved |
| Outstanding Actions | To be recorded, if any |

