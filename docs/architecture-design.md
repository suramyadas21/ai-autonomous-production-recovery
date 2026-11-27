# AI Autonomous Production Recovery Platform

## 1. Architecture Overview

### 1.1 Purpose

The platform is designed to detect application incidents, investigate their causes using AI, generate potential fixes, validate those fixes in an isolated environment, and recover the application safely.

The platform supports two operating modes:

- **Autonomous Mode:** Low-risk changes can be applied automatically after successful validation and policy checks.
- **Human-Approved Mode:** An authorized operator must approve a validated change before it is applied.

Both modes enforce security policies, validation, audit logging, and recovery safeguards.

### 1.2 Architecture Principles

1. **Spec-driven development:** Requirements and architecture are defined and reviewed before implementation generation.
2. **Service-oriented design:** Capabilities are separated into well-defined services with clear responsibilities.
3. **Cloud-ready, local-first:** The initial implementation runs locally without requiring AWS services.
4. **AI-provider independence:** AI integration is abstracted behind a provider interface.
5. **Security by design:** Authentication, authorization, secrets management, and workspace isolation are mandatory.
6. **Safe recovery:** Every proposed change must pass validation and policy checks.
7. **Human control:** Human-Approved Mode remains available, and high-risk actions cannot bypass policy restrictions.
8. **Observability:** Incidents, decisions, execution results, and recovery outcomes are recorded.

### 1.3 High-Level Architecture

The platform contains the following major components:

- **Frontend Dashboard:** Displays incidents, investigation results, recovery progress, approvals, and reports.
- **Core API Service:** Provides secure APIs and manages incidents, users, approvals, and reporting.
- **Recovery Orchestrator:** Coordinates the incident lifecycle and manages both operating modes.
- **AI Investigation Service:** Analyses incident evidence and proposes potential fixes.
- - **Patch and Validation Service:** Coordinates AI-based patch generation, independently validates proposed code changes, executes tests in an isolated workspace, and provides validation results.
- **Recovery Verification Service:** Checks whether the application has recovered and coordinates rollback when necessary.
- **Persistence and Audit Layer:** Stores incident information, decisions, execution history, and reports.

### 1.4 Logical Architecture Diagram

```mermaid
flowchart TD
    U[Operator / User]
    UI[React Frontend Dashboard]
    API[Core API Service]
    ORCH[Recovery Orchestrator]
    POLICY[Recovery Policy and Risk Engine]
    AI[AI Investigation Service]
    PATCH[Patch and Validation Service - AI Generation and Independent Validation]
    VERIFY[Recovery Verification Service]
    DB[(PostgreSQL Database)]
    AUDIT[Audit and Reporting]

    U --> UI
    UI --> API
    API --> ORCH

    ORCH --> POLICY
    ORCH --> AI
    AI --> ORCH

   ORCH --> PATCH
   PATCH --> ORCH

    ORCH --> VERIFY
    VERIFY --> ORCH

    API --> DB
    ORCH --> DB
    AI --> DB
    VALIDATE --> DB
    VERIFY --> DB
    AUDIT --> DB
    ORCH --> AUDIT
```
### 1.5 Deployment Approach

The initial implementation will run locally using Docker Compose. The architecture will avoid direct dependencies on AWS-specific services.

Future AWS deployment options may include container hosting, managed databases, object storage, messaging services, and centralized monitoring.

These mappings will be documented separately and will not be required for the initial local demonstration.

### 1.6 Architecture Scope

This diagram represents the logical architecture. The final design will identify which components need independent deployment and which can initially run together. Service boundaries will be finalized before implementation begins.
## 2. Service Boundaries and Responsibilities

### 2.1 Service Decomposition

The platform will use the following service boundaries.

| Component | Deployment boundary | Responsibilities |
|---|---|---|
| Frontend Dashboard | Independent application | User interface, incident monitoring, approval screens, reports |
| Core API Service | Independent service | Authentication, incident management, approval APIs, reporting APIs |
| Recovery Orchestrator | Independent service | Workflow coordination, state transitions, execution modes |
| AI Investigation Service | Independent service | Incident analysis, evidence interpretation, root-cause suggestions, fix recommendations |
| Patch and Validation Service | Independent service | AI-based patch generation, independent patch validation, isolated execution, unit tests, integration tests and validation results. |
| Recovery Verification | Module within Recovery Orchestrator initially | Health checks, recovery confirmation, rollback coordination |
| Policy and Risk Engine | Module within Recovery Orchestrator initially | Risk classification, policy evaluation, autonomous execution decisions |
| Persistence and Audit | Shared infrastructure capability | Incident data, workflow history, approvals, audit events, reports |

### 2.2 Frontend Dashboard

Responsibilities:
- Display incident lists and incident details.
- Show AI investigation findings and proposed fixes.
- Display validation results and recovery status.
- Provide approval and rejection actions in Human-Approved Mode.
- Display reports and audit history.

Security:
- Never store backend secrets or AI provider credentials.
- Enforce role-based access through backend APIs.
- Do not directly access the database.

### 2.3 Core API Service

Responsibilities:
- Authenticate and authorize requests.
- Create and retrieve incidents.
- Expose workflow and status information.
- Accept approval or rejection decisions.
- Provide reporting and audit APIs.
- Validate incoming requests and enforce API contracts.

### 2.4 Recovery Orchestrator

Responsibilities:
- Manage the incident lifecycle.
- Coordinate investigation, patch generation, validation, and recovery.
- Maintain valid workflow state transitions.
- Select Autonomous Mode or Human-Approved Mode.
- Handle timeouts, retries, and duplicate execution protection.
- Coordinate recovery verification and rollback.

### 2.5 AI Investigation Service

Responsibilities:
- Receive structured incident evidence.
- Analyse error details, logs, and relevant application context.
- Identify probable root causes.
- Recommend corrective actions.
- Return structured investigation results and confidence information.

AI integration:
- Use a provider-independent interface.
- Implement an OpenAI-backed provider for the initial real AI integration.
- Retain a mock provider for deterministic automated testing.
- Keep API credentials outside source code and frontend configuration.

### 2.6 Patch and Validation Service

**Responsibility:**

- Receive patch-generation requests from the Recovery Orchestrator.
- Coordinate with the AI Patch Generation component to obtain the proposed code diff.
- Store the generated patch with its version and source revision details.
- Independently validate the proposed patch in an isolated workspace.
- Execute applicable unit, integration, contract and security tests.
- Produce validation results and supporting evidence.
- Return the validation outcome to the Recovery Orchestrator.

**Important Design Boundary:**

The AI Patch Generation component generates the proposed code changes. The Patch and Validation Service independently validates those changes. It must not approve patches or bypass the Recovery Policy, approval controls or execution safeguards.

### 2.7 Policy and Risk Engine

Responsibilities:
- Classify proposed changes by risk.
- Evaluate whether automatic application is permitted.
- Block prohibited or high-risk changes.
- Enforce patch restrictions and validation requirements.
- Record policy decisions for audit.

Autonomous Mode must never override a policy rejection.

### 2.8 Persistence and Audit

The initial implementation will use PostgreSQL.

It will store:
- Incidents and incident evidence references.
- Investigation results.
- Patch proposals and versions.
- Validation results.
- Approval decisions.
- Risk and policy decisions.
- Recovery verification results.
- Reports and audit events.

### 2.9 Communication Principles

- Frontend communicates with the Core API through REST APIs.
- The Core API coordinates workflow execution through the Recovery Orchestrator.
- The Orchestrator communicates with AI Investigation and Patch and Validation services through defined service contracts.
- Services access persistent data through controlled repository interfaces.
- Service communication must use explicit request identifiers and correlation identifiers.
- Asynchronous messaging may be introduced when required; it is not mandatory for the initial local implementation.

### 2.10 Deployment Evolution

For the initial local demonstration, the independently deployable boundaries will run as separate processes or containers using Docker Compose.

The Recovery Verification and Policy and Risk Engine will initially remain modules inside the Recovery Orchestrator. They may become independent services later if scaling, ownership, or operational requirements justify the additional complexity.
## 3. End-to-End Recovery Workflow

### 3.1 Incident Lifecycle

The platform follows this workflow:

1. **Incident Detection:** An application error or rendering failure is detected and submitted to the platform.
2. **Incident Creation:** The Core API creates an incident with a unique incident ID and records the available evidence.
3. **Investigation:** The Recovery Orchestrator sends incident details to the AI Investigation Service.
4. **Root Cause Analysis:** The AI service analyses the evidence and returns probable causes, confidence information, and recommended corrective actions.
5. **AI Patch Generation:** The Patch Generation component within the Patch and Validation Service sends investigation findings and relevant source-code context to the configured AI provider, which generates a proposed code diff.

6. **Patch Validation:** The Patch and Validation Service independently checks the generated diff, including patch integrity, permitted file access, and source revision.

7. **Automated Testing:** The service executes applicable unit, integration, contract and security tests in an isolated workspace.

8. **Risk Assessment:** The Policy and Risk Engine independently evaluates the generated patch, validation results and potential impact to determine its risk level and execution eligibility.

9. **Recovery Execution:** If permitted, the validated patch is applied to the controlled target workspace.
10. **Recovery Verification:** The Recovery Verification module checks whether the application has recovered.
11. **Rollback or Retry:** If recovery fails, the platform follows the configured retry and rollback policies.
12. **Reporting:** The platform generates an incident report containing investigation, validation, policy, execution, and recovery evidence.

### 3.2 Autonomous Mode

In Autonomous Mode:

1. The incident is investigated by the AI service.
2. An AI-generated patch is independently validated in an isolated workspace.
3. The Policy and Risk Engine evaluates the change.
4. Low-risk changes that satisfy all policies can be applied automatically.
5. Medium-risk changes require additional configured checks before they can proceed.
6. High-risk, critical, uncertain, or prohibited changes are blocked and escalated for human review.
7. The platform verifies recovery after application.
8. Failed recovery triggers the configured rollback and retry process.
9. Every decision and action is recorded.

Autonomous Mode does not mean unrestricted execution. Policy checks and validation are mandatory.

### 3.3 Human-Approved Mode

In Human-Approved Mode:

1. The platform investigates the incident.
2. An AI-generated patch is independently validated in an isolated workspace.
3. The platform presents the proposed patch, risk assessment, and validation evidence.
4. An authorized operator reviews the exact validated patch version and explicitly approves or rejects the proposal.
5. Approval allows the platform to proceed with application.
6. Rejection prevents application and records the decision.
7. A changed patch must undergo validation again and receive a new approval.
8. The platform verifies recovery and generates a report.

### 3.4 Workflow State Management

The Orchestrator will maintain explicit incident states.

Proposed states:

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

Only explicitly defined state transitions are permitted. Invalid transitions must be rejected and recorded.

### 3.4.1 Permitted Workflow State Transitions

The Recovery Orchestrator must enforce the following permitted state transitions:

| ID | Current State | Next State | Condition |
|---|---|---|---|
| T-01 | DETECTED | CREATED | Incident successfully registered |
| T-02 | CREATED | INVESTIGATING | Investigation initiated |
| T-03 | INVESTIGATING | INVESTIGATION_COMPLETED | Investigation successful |
| T-04 | INVESTIGATING | INVESTIGATING | Transient provider failure; within `MAX_INVESTIGATION_ATTEMPTS` limit |
| T-05 | INVESTIGATING | FAILED | Investigation attempt limit exhausted or non-retryable error |
| T-06 | INVESTIGATION_COMPLETED | PATCH_PREPARING | Patch generation initiated |
| T-07 | PATCH_PREPARING | PATCH_READY | AI-generated patch successfully received |
| T-08 | PATCH_PREPARING | PATCH_PREPARING | Transient provider failure; within `MAX_PATCH_GEN_ATTEMPTS` limit; counter independent of investigation counter |
| T-09 | PATCH_PREPARING | FAILED | Patch generation attempt limit exhausted or non-retryable error |
| T-10 | PATCH_READY | VALIDATING | Independent validation initiated; unique validation ID assigned |
| T-11 | VALIDATING | VALIDATION_PASSED | All mandatory validation checks pass |
| T-12 | VALIDATING | VALIDATION_FAILED | One or more mandatory checks fail due to patch content — **substantive failure only**; infrastructure transients do not trigger this transition |
| T-13 | VALIDATION_FAILED | PATCH_PREPARING | Operator requests a new patch version; within `MAX_REWORK_ATTEMPTS` limit |
| T-14 | VALIDATION_FAILED | FAILED | Rework attempt limit exhausted |
| T-15 | VALIDATION_PASSED | POLICY_BLOCKED | Policy Engine blocks execution (High, Critical, Prohibited or Uncertain risk) |
| T-16 | VALIDATION_PASSED | AWAITING_APPROVAL | Human-Approved Mode requires approval; or Autonomous Mode with medium-risk patch |
| T-17 | VALIDATION_PASSED | APPLYING | Autonomous Mode; low-risk patch; policy explicitly authorizes execution |
| T-18 | POLICY_BLOCKED | PATCH_PREPARING | Remediable block; operator requests rework; within `MAX_REWORK_ATTEMPTS` limit |
| T-19 | POLICY_BLOCKED | FAILED | Block is Prohibited, irremediable or rework limit exhausted |
| T-20 | POLICY_BLOCKED | REPORTED | Authorized operator explicitly closes the incident; rework not requested |
| T-21 | AWAITING_APPROVAL | APPROVED | Authorized approver approves the exact patch version |
| T-22 | AWAITING_APPROVAL | REJECTED | Authorized approver rejects the patch |
| T-23 | REJECTED | PATCH_PREPARING | Operator requests rework; within `MAX_REWORK_ATTEMPTS` limit |
| T-24 | REJECTED | FAILED | Rework attempt limit exhausted |
| T-25 | REJECTED | REPORTED | Authorized operator explicitly closes the incident; no rework requested |
| T-26 | APPROVED | APPLYING | Approval and policy checks are revalidated; operating mode confirmed unchanged |
| T-27 | APPLYING | VERIFYING | Patch application succeeds |
| T-28 | APPLYING | ROLLBACK_IN_PROGRESS | Patch application fails, produces a partial change, or outcome is uncertain after timeout |
| T-29 | VERIFYING | RECOVERED | Recovery verification succeeds |
| T-30 | VERIFYING | ROLLBACK_IN_PROGRESS | Recovery verification fails or cannot be resolved |
| T-31 | ROLLBACK_IN_PROGRESS | ROLLED_BACK | Rollback succeeds; original state restored and verified |
| T-32 | ROLLBACK_IN_PROGRESS | FAILED | Rollback fails irrecoverably |
| T-33 | ROLLED_BACK | PATCH_PREPARING | Operator requests another recovery attempt; within `MAX_RECOVERY_ATTEMPTS` limit |
| T-34 | ROLLED_BACK | FAILED | Recovery attempt limit exhausted |
| T-35 | ROLLED_BACK | REPORTED | Authorized operator explicitly closes the incident; no retry requested |
| T-36 | RECOVERED | REPORTED | Recovery report generated and durably persisted |
| T-37 | FAILED | REPORTED | Failure details recorded and report durably persisted |
| T-39 | VALIDATING | VALIDATING | Validation infrastructure transient failure (workspace setup, test runner crash — not a test result); within `MAX_VALIDATION_ATTEMPTS` limit; same patch version retained; new validation ID assigned |
| T-40 | VALIDATING | FAILED | Validation infrastructure attempt limit exhausted; patch was never substantively evaluated; `failure_category` = VALIDATION_INFRASTRUCTURE_EXHAUSTED |

**Transition count:** 39 transitions (T-01 through T-37, plus T-39 and T-40; T-38 is not defined — see §3.4.2).

**Transition Enforcement Rules:**

- Only the Recovery Orchestrator can authorize workflow state transitions.
- Invalid transitions must be rejected and recorded.
- Every transition must include a timestamp, incident ID and correlation ID.
- Patch version, validation result, risk decision and approval must be rechecked before execution.
- A modified patch must undergo fresh validation and approval where required.
- Failed operations must not bypass validation or execution safeguards.
- T-12 fires only for substantive patch failures. Infrastructure transients use T-39 and T-40.
- T-39 retains the same patch version and assigns a new validation ID for each infrastructure retry attempt.
- T-40 fires when `validation_attempt_count` equals `MAX_VALIDATION_ATTEMPTS` for infrastructure failures; the patch is not classified as substantively failed.

### 3.4.2 Operating Mode Lock

The operating mode must not be changed once an incident reaches the APPROVED state.

An administrator attempting to change the operating mode while any incident is in the APPROVED state must be refused. The platform must return an error indicating that a pending approval exists for the affected incident. The administrator must wait until the incident transitions out of APPROVED (by proceeding to APPLYING, or being resolved) before the mode change is permitted for new incidents.

This restriction ensures that an approval granted under one operating mode cannot silently authorize execution under a different mode, and that no incident in APPROVED can be left without a valid exit path.

The mode-lock applies per incident. Mode changes are permitted when no incident is currently in the APPROVED state.

### 3.5 Failure Handling

The workflow must handle:

- AI provider failures and timeouts.
- Invalid or incomplete AI responses.
- Patch preparation failures.
- Substantive validation failures (patch content fails one or more checks).
- Validation infrastructure failures (workspace setup, test runner, or isolation environment unavailable).
- Policy rejection.
- Approval timeout or rejection.
- Patch application failures.
- Recovery verification failures.
- Database or service communication failures.

Retries must be limited and configured. Operations that may be repeated must use idempotency controls to prevent duplicate changes.

Validation failures must distinguish between substantive failures (the patch did not pass a check) and infrastructure failures (the validation environment could not complete the attempt). T-12 handles substantive failures only. T-39 retries infrastructure failures with the same patch version and a new validation ID. T-40 fires when the infrastructure retry limit is exhausted without the patch ever being evaluated.

### 3.6 Workflow Diagram

```mermaid
flowchart TD
    A[Detect Incident] --> B[Create Incident]
    B --> C[AI Investigation]
    C --> D[AI Patch Generation]
    D --> E[Independent Patch Validation]
    E -->|Failed| F[Record Failure]
    F --> R[Generate Report]

    E -->|Passed| T[Run Automated Tests]
    T -->|Failed| F
    T -->|Passed| G[Risk Assessment]

    G -->|Blocked / High Risk| H[Escalate to Human]
    H --> R

    G -->|Eligible| I{Operating Mode}
    I -->|Autonomous| J[Apply Policy Decision]
    I -->|Human Approved| K[Request Approval]

    K -->|Rejected| R
    K -->|Approved| J

    J --> L[Apply Patch]
    L --> M[Verify Recovery]
    M -->|Success| N[Recovered]
    M -->|Failure| O[Rollback / Retry]
    O --> R
    N --> R
```

> **Note:** This diagram is a high-level workflow overview. It does not reflect every state, transition or retry path. The authoritative definition of all 39 permitted state transitions, their guards, counters and outcomes is the numbered table in §3.4.1. For infrastructure retry and exhaustion paths (T-39, T-40), the operating-mode lock (§3.4.2), and the five retry counters (§7.3), refer to those sections.

### 3.7 Recovery Safety Rules

- No patch may bypass automated validation.
- No patch may be applied outside the isolated target workspace.
- Autonomous execution must comply with risk policies.
- Human-Approved Mode requires an authorized approval.
- A modified patch requires fresh validation and, where applicable, fresh approval.
- Rollback and execution outcomes must be recorded.
- The platform must provide an emergency mechanism to disable autonomous execution.
- The operating mode must not be changed while any incident is in the APPROVED state. See §3.4.2.
## 4. API Contracts
### 4.1 API Design Principles

- Use REST APIs over HTTPS.
- Use JSON for request and response payloads.
- Use versioned endpoints with the `/api/v1` prefix.
- Validate all incoming requests.
- Use consistent error response structures.
- Require authentication and authorization for protected endpoints.
- Include request IDs and correlation IDs for traceability.
- Apply idempotency keys to operations that may be retried.
- Do not expose internal service credentials or AI provider keys.

### 4.2 Core API Endpoints

| Method | Endpoint | Purpose |
|---|---|---|
| POST | `/api/v1/incidents` | Create an incident |
| GET | `/api/v1/incidents` | List incidents |
| GET | `/api/v1/incidents/{incident_id}` | Retrieve incident details |
| GET | `/api/v1/incidents/{incident_id}/timeline` | Retrieve workflow history |
| POST | `/api/v1/incidents/{incident_id}/investigate` | Start investigation |
| GET | `/api/v1/incidents/{incident_id}/investigation` | Retrieve investigation results |
| POST | `/api/v1/incidents/{incident_id}/patches` | Initiate AI-based patch generation for an investigated incident |
| GET | `/api/v1/incidents/{incident_id}/patches` | Retrieve patch proposals |
| POST | `/api/v1/incidents/{incident_id}/validate` | Start patch validation |
| GET | `/api/v1/incidents/{incident_id}/validation` | Retrieve validation results |
| POST | `/api/v1/incidents/{incident_id}/approvals` | Submit approval or rejection |
| POST | `/api/v1/incidents/{incident_id}/recover` | Request permitted recovery |
| GET | `/api/v1/incidents/{incident_id}/recovery` | Retrieve recovery status |
| GET | `/api/v1/incidents/{incident_id}/report` | Retrieve incident report |
| GET | `/api/v1/health` | Check service health |

### 4.3 Incident Creation Contract

**Request**

```json
{
  "application_name": "demo-web-app",
  "environment": "local",
  "error_type": "rendering_failure",
  "error_message": "Application failed to render",
  "source": "frontend",
  "evidence": {
    "route": "/dashboard",
    "timestamp": "2026-11-07T10:00:00Z"
  }
}
```

**Response**

```json
{
  "incident_id": "generated-uuid",
  "status": "CREATED",
  "message": "Incident created successfully"
}
```

### 4.4 Investigation Result Contract

```json
{
  "incident_id": "generated-uuid",
  "provider": "openai",
  "probable_root_cause": "Missing data handling caused rendering failure",
  "confidence": 0.92,
  "findings": [
    "Application data was unavailable",
    "The component did not handle the empty response"
  ],
  "recommended_actions": [
    "Add safe handling for empty data responses"
  ],
  "requires_human_review": false
}
```

Confidence represents the provider's assessment, not a guarantee of correctness.

### 4.5 Patch Proposal Contract

**Patch Generation Request**

```json
{
  "investigation_id": "generated-investigation-id",
  "source_revision": "source-commit-or-version",
  "source_context_reference": "reference-to-permitted-source-context"
}
```

**Initial Generation Response**

HTTP Status: `202 Accepted`

```json
{
  "incident_id": "generated-uuid",
  "investigation_id": "generated-investigation-id",
  "patch_id": "generated-patch-id",
  "patch_version": 1,
  "generation_status": "PENDING",
  "status": "GENERATING",
  "message": "AI patch generation has been initiated"
}
```

**Generation Status Values:**

- `PENDING` – Request accepted and waiting for processing.
- `IN_PROGRESS` – AI provider is generating the proposed patch.
- `COMPLETED` – Patch generation completed successfully.
- `FAILED` – Patch generation failed.

The frontend can use the existing GET patch endpoint to retrieve the latest generation status and patch details.

The API must return appropriate error responses if the request is invalid, unauthorized, or cannot be initiated.

The API must verify that the investigation belongs to the specified incident and that the source revision is valid before initiating patch generation.
```json
{
  "incident_id": "generated-uuid",
  "investigation_id": "generated-investigation-id",
  "patch_id": "generated-patch-id",
  "patch_version": 1,
  "source_revision": "source-commit-or-version",
  "description": "Handle missing application data safely",
  "files_changed": [
    "src/components/Dashboard.tsx"
  ],
  "diff": "patch-content",
  "generation_status": "COMPLETED",
  "status": "PROPOSED"
}
```

**Field descriptions:**
- `patch_version`: Version of the generated patch.
- `source_revision`: Source-code revision against which the patch was generated.
- `generation_status`: Status of AI patch generation.
- `status`: Overall patch proposal status.

### 4.6 Validation Result Contract
```json
{
  "incident_id": "generated-uuid",
  "patch_id": "generated-patch-id",
  "patch_version": 1,
  "validation_id": "generated-validation-id",
  "source_revision": "source-commit-or-version",
  "status": "PASSED",
  "failure_category": null,
  "unit_tests": {
    "passed": 25,
    "failed": 0
  },
  "integration_tests": {
    "passed": 8,
    "failed": 0
  },
  "contract_tests": {
    "passed": 5,
    "failed": 0
  },
  "security_checks": {
    "status": "PASSED"
  }
}
```

**`failure_category` field:**

| Value | When populated | Set by |
|---|---|---|
| `null` | Validation passed (status = PASSED) | Patch and Validation Service |
| `SUBSTANTIVE` | One or more mandatory checks failed due to patch content (status = FAILED); T-12 fired | Patch and Validation Service |
| `INFRASTRUCTURE_TRANSIENT` | Validation environment could not complete the attempt; patch not evaluated (status = ABANDONED); T-39 fired | Patch and Validation Service |

The `failure_category` field must be included in every validation result response. It is `null` when validation passed. The Patch and Validation Service assigns only `SUBSTANTIVE` or `INFRASTRUCTURE_TRANSIENT`; it never assigns `VALIDATION_INFRASTRUCTURE_EXHAUSTED`. That value is determined by the Recovery Orchestrator when it evaluates `validation_attempt_count` against `MAX_VALIDATION_ATTEMPTS` and fires T-40, recording the outcome at the incident level.

Example test counts are illustrative. Actual values must come from test execution.

### 4.7 Approval Contract
**Approval Request**

```json
{
  "patch_id": "generated-patch-id",
  "patch_version": 1,
  "validation_id": "generated-validation-id",
  "decision": "APPROVE",
  "comments": "Validation evidence reviewed"
}
```

**Allowed decisions:**
- `APPROVE`
- `REJECT`

**Approval Rules:**

- Only an authorized approver can submit a decision.
- The patch must have passed validation.
- The approval must refer to the exact current patch version.
- Approval for an older patch version must never authorize a newer version.
- The decision must be recorded in the audit trail.

### 4.8 Recovery Execution Contract

**Recovery Execution Request**

```json
{
  "incident_id": "generated-uuid",
  "patch_id": "generated-patch-id",
  "patch_version": 1,
  "validation_id": "generated-validation-id"
}
```

**Execution Rules:**

- The backend must independently verify the current operating mode.
- The backend must verify the risk decision and policy eligibility.
- The patch must have passed validation for the exact patch version.
- In Human-Approved Mode, explicit approval from an authorized operator is mandatory.
- In Autonomous Mode, execution is permitted only for policy-authorized low-risk patches after successful validation.
- High-risk, critical, prohibited or uncertain patches must be blocked or escalated.
- The backend must prevent duplicate execution requests using idempotency controls.
- A client request alone must never authorize unsafe execution.

### 4.9 Standard Error Response

**Standard Error Response**

```json id="7h2k9p"
{
  "error": {
    "code": "VALIDATION_FAILED",
    "message": "The proposed patch did not pass validation",
    "request_id": "generated-request-id",
    "correlation_id": "generated-correlation-id"
  }
}
```

**Error Handling Rules:**

- Error codes must be consistent across services.
- Error messages must be clear and must not expose sensitive information.
- The request ID and correlation ID must support troubleshooting and log tracing.
- Errors must be logged with relevant incident and service context.

### 4.10 Internal Service Contracts

Internal services must use versioned request and response schemas.

Every workflow request should include:

- Incident ID.
- Correlation ID.
- Request ID.
- Relevant patch or execution ID, where applicable.
- Operation timeout or deadline, where applicable.
- Idempotency key for operations that require duplicate-request protection.

**Internal Service Security:**

- Internal service authentication must be enforced independently of frontend authentication.
- Each service must authenticate using its own service identity.
- Service-to-service authorization must follow the principle of least privilege.
- Sensitive credentials must be securely managed and must not be exposed to the frontend.

**Reliability:**

- Internal service requests must support appropriate timeout and error handling.
- Retried operations must not create unintended duplicate actions.
- Request and correlation IDs must be propagated across service calls for traceability.

## 5. Data Model and Database Design

### 5.1 Database Strategy

The initial implementation will use PostgreSQL.

The persistence layer will:

- Store structured incident and recovery information.
- Maintain relationships between incidents, investigations, patches, validations and approvals.
- Preserve workflow history and audit events.
- Support transaction management and data consistency.
- Use database migrations for schema evolution.

**Database Access and Data Ownership:**

- Database access must be implemented through repository interfaces so that the application is not tightly coupled to a particular database provider.
- Each service must maintain logical ownership of its data and associated database operations.
- Services must not directly access or modify another service's tables.
- Cross-service data access must happen through defined service APIs or internal contracts.
- The initial implementation may use a single PostgreSQL database instance while maintaining logical data ownership boundaries.



### 5.2 Core Entities

| Entity | Purpose |
|---|---|
| Incident | Stores incident details, application information, environment, and current status |
| IncidentEvidence | Stores references to logs, error details, screenshots, and other evidence |
| Investigation | Stores AI investigation findings and recommendations |
| InvestigationAttempt | AI Investigation-owned durable PROCESSING, SUCCEEDED or FAILED record for each provider attempt; successful attempts reference the resulting Investigation, and failure details contain only bounded categories and fixed safe messages |
| PatchProposal | Stores proposed changes, patch versions, descriptions, and risk information |
| ValidationRun | Stores validation execution results and test evidence |
| Approval | Stores operator decisions and approval history |
| RecoveryExecution | Stores patch application and recovery execution details |
| RecoveryVerification | Stores health-check results and recovery outcomes |
| WorkflowEvent | Records incident state transitions and workflow events |
| AuditEvent | Records security-sensitive actions and policy decisions |
| PolicyDecision | Stores structured risk evaluation and policy decision records |
| RecoveryPolicy | Stores configurable risk and execution policies |
| IncidentReport | Stores generated recovery reports |
| IdempotencyRecord | Stores idempotency keys, request fingerprints and result snapshots for retryable operations |
| InvestigationIdempotencyRecord | AI Investigation-owned key, request fingerprint, execution status, safe replay snapshot/reference and expiry for investigation requests; distinct from Core API IdempotencyRecord |

### 5.3 Entity Relationships

```mermaid
erDiagram
    INCIDENT ||--o{ INCIDENT_EVIDENCE : contains
    INCIDENT ||--o{ INVESTIGATION : has
    INVESTIGATION ||--o{ PATCH_PROPOSAL : generates
    INCIDENT ||--o{ PATCH_PROPOSAL : produces
    PATCH_PROPOSAL ||--o{ VALIDATION_RUN : validated_by
    VALIDATION_RUN ||--o{ APPROVAL : supports
    PATCH_PROPOSAL ||--o{ APPROVAL : receives
    VALIDATION_RUN ||--o{ RECOVERY_EXECUTION : authorizes
    APPROVAL o|--o| RECOVERY_EXECUTION : authorizes
    PATCH_PROPOSAL ||--o{ RECOVERY_EXECUTION : applied_through
    RECOVERY_EXECUTION ||--o{ RECOVERY_VERIFICATION : verified_by
    INCIDENT ||--o{ WORKFLOW_EVENT : records
    INCIDENT ||--o{ AUDIT_EVENT : records
    INCIDENT ||--o{ INCIDENT_REPORT : generates
    INCIDENT ||--o{ POLICY_DECISION : evaluated_by
    PATCH_PROPOSAL ||--o{ POLICY_DECISION : classified_by
    VALIDATION_RUN ||--o{ POLICY_DECISION : informs
    INCIDENT ||--o{ IDEMPOTENCY_RECORD : tracked_by
  ```

### 5.4 Important Data Attributes

**Incident**
- incident_id: UUID primary key
- application_name
- environment
- error_type
- error_message
- source
- status
- execution_mode
- created_at
- updated_at

**Investigation**
- investigation_id: UUID primary key
- incident_id: foreign key
- provider_name
- model_name
- probable_root_cause
- confidence
- findings
- recommendations
- source_revision
- created_at

**PatchProposal**
- patch_id: UUID primary key
- incident_id: foreign key
- investigation_id: foreign key
- version
- source_revision
- description
- patch_content or patch_storage_reference
- generation_status
- risk_level
- status
- created_at

**ValidationRun**
- validation_id: UUID primary key
- patch_id: foreign key
- patch_version
- source_revision
- validation_status: PASSED | FAILED | ABANDONED
- failure_category: SUBSTANTIVE | INFRASTRUCTURE_TRANSIENT | null (populated when validation_status is FAILED or ABANDONED; set by the Patch and Validation Service; VALIDATION_INFRASTRUCTURE_EXHAUSTED is never assigned to a ValidationRun — see IncidentReport)
- unit_test_results
- integration_test_results
- contract_test_results
- security_check_results
- started_at
- completed_at

`ABANDONED` status is set when T-39 fires: the in-progress validation run is superseded by an infrastructure retry. Every abandoned record carries `failure_category` = INFRASTRUCTURE_TRANSIENT, set by the Patch and Validation Service. The Recovery Orchestrator increments `validation_attempt_count` and decides whether to fire T-39 (retry) or T-40 (exhaustion). When T-40 fires, the incident transitions to FAILED; `VALIDATION_INFRASTRUCTURE_EXHAUSTED` is recorded at the incident and report level by the Orchestrator — not on any ValidationRun record. All ValidationRun records (each ABANDONED with INFRASTRUCTURE_TRANSIENT) are preserved for audit. The patch version is unchanged throughout all T-39 retries and T-40 termination.

**Approval**
- approval_id: UUID primary key
- patch_id: foreign key
- patch_version
- validation_id: foreign key
- operator_id
- decision
- comments
- decided_at

**RecoveryExecution**
- execution_id: UUID primary key
- patch_id: foreign key
- patch_version
- validation_id: foreign key
- approval_id: nullable foreign key
- execution_mode
- execution_status
- idempotency_key
- started_at
- completed_at

**PolicyDecision**
- policy_decision_id: UUID primary key
- incident_id: foreign key
- patch_id: foreign key
- patch_version
- validation_id: foreign key
- source_revision
- policy_version
- risk_level
- decision
- reason
- evaluation_results (structured risk evaluation evidence)
- created_at

Every risk decision must record the incident ID, patch ID, patch version, source revision, validation ID, policy version, risk level, evaluation results, decision, timestamp and reason. Risk decisions must be retained as auditable records and must not be silently modified. See §11.5.

**IncidentReport**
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

`failure_category` on IncidentReport is scoped to validation-related terminal failures only. `SUBSTANTIVE` is set when T-12 caused the terminal VALIDATION_FAILED path that exhausted rework attempts. `VALIDATION_INFRASTRUCTURE_EXHAUSTED` is set by the Recovery Orchestrator when T-40 fires. `null` applies in all other cases: successful recovery (RECOVERED → REPORTED), authorized operator closures (REJECTED/POLICY_BLOCKED/ROLLED_BACK → REPORTED), and FAILED states reached by non-validation paths (investigation exhaustion via T-05, patch-generation exhaustion via T-09, rollback failure via T-32, recovery limit exhaustion via T-34). For those non-validation FAILED paths, the terminal state transition and the linked WorkflowEvent and AuditEvent records preserve the specific failure reason.

**IdempotencyRecord**
- idempotency_record_id: UUID primary key
- idempotency_key: String, not null
- operation_type: String, not null (e.g. CREATE_INCIDENT)
- request_fingerprint: String, not null (SHA-256 of the canonical request body)
- execution_status: PROCESSING | COMPLETED | CONFLICT (see lifecycle below)
- result_reference: UUID, nullable (incident_id or other entity ID of the created resource)
- result_snapshot: JSON, nullable (full response body for exact replay on repeated requests)
- expires_at: DateTime (UTC) — records may be purged after this timestamp; configurable via IDEMPOTENCY_RETENTION_SECONDS
- created_at: DateTime (UTC)

**Unique constraint:** `(idempotency_key, operation_type)`. Enforced at the database level to prevent concurrent requests from both inserting a record for the same key and operation type.

**Execution status lifecycle:**

1. `PROCESSING` — written atomically at the start of the operation, before any resource is created. If a concurrent request reads this status for the same key, it treats the operation as in progress and either waits or returns a 409 conflict to the caller (consistent with §7.5: concurrent requests using the same key must resolve to a single operation).
2. `COMPLETED` — written atomically in the same database transaction that creates the resource (e.g. the Incident row). `result_reference` and `result_snapshot` are populated at this point. A repeated request with the same key and same fingerprint reads COMPLETED and returns the stored snapshot without re-creating the resource.
3. `CONFLICT` — written when the same key is presented with a different request fingerprint. The original COMPLETED record is preserved and a 409 is returned. The CONFLICT status is never written over a COMPLETED record.

**Failure and interruption handling:**

If the operation fails after the PROCESSING record is written but before COMPLETED is written (e.g. a database error, process crash, or timeout), the record remains in PROCESSING. A subsequent request with the same key detects PROCESSING status. The platform does not automatically retry from PROCESSING — it returns a 409 with a message indicating that the previous operation for this key did not complete, and instructs the caller to use a new idempotency key. This prevents silent duplicate creation while remaining safe across restarts.

**Response replay:**

When a repeated request with the same key and same fingerprint is received and the status is COMPLETED, the stored `result_snapshot` is returned verbatim. The caller receives the exact same response as the original request, including the original `incident_id`. No new resource is created.

**Retention:**

The `expires_at` field is computed at insert time as `now() + IDEMPOTENCY_RETENTION_SECONDS` (environment-configurable, default 86400 seconds / 24 hours). Records with `expires_at < now()` may be purged by a background sweep. Purged records are treated as if they never existed — a new request with an expired key is processed as a fresh operation.

**Data ownership:** Core API. See §13.4.

### 5.5 Data Integrity and Consistency

- Use UUIDs for primary identifiers.
- Enforce foreign-key relationships and appropriate database constraints.
- Use database transactions for critical state changes.
- Prevent duplicate recovery executions using idempotency keys and appropriate database constraints.
- Maintain immutable patch version history. Each modified patch must create a new version.
- Ensure validation records reference the exact patch ID, patch version and source revision.
- Ensure approvals reference the exact patch version and successful validation record.
- Never treat an approval for an older patch version as approval for a modified patch.
- Ensure recovery executions reference the exact validated patch version.
- Enforce the requirement for a valid approval in Human-Approved Mode. Autonomous Mode must follow its policy-based authorization rules.
- Record important workflow transitions and policy decisions.
- Store timestamps consistently in UTC.
- Ensure concurrent requests cannot bypass validation, approval or execution safeguards.
- Enforce a unique database constraint on `(idempotency_key, operation_type)` in the IdempotencyRecord table to prevent concurrent requests from each inserting a record for the same key; the second writer receives a unique-constraint error and must read the existing record.

### 5.6 Sensitive Data Handling

- Do not store API keys, passwords or access tokens in application tables.
- Avoid storing unnecessary personal or sensitive information in incident evidence.
- Restrict access to logs, incident evidence, AI prompts and generated patch content.
- Redact secrets and sensitive information before sending context to external AI providers.
- Do not expose credentials or sensitive application data in error messages or logs.
- Apply appropriate retention and deletion policies.
- Use encrypted database connections and storage encryption when deployed in a cloud environment.
- Store credentials securely using environment-based configuration for local deployment and a managed secrets service for future cloud deployment.
- Record security-sensitive access and administrative actions in the audit trail.

### 5.7 Local and Future Cloud Compatibility 

**Initial Deployment:**
- PostgreSQL running locally through Docker Compose.
- Database schema managed through migrations.
- Persistent local database volume.
- Database connection details managed through environment-based configuration.
- No AWS credentials or AWS-specific dependencies required for local execution.

**Future AWS Option:**
- Amazon RDS for PostgreSQL.
- AWS Secrets Manager for database credentials.
- Appropriate backup, monitoring and recovery mechanisms.

The application will use configuration and repository abstractions rather than direct AWS database dependencies.

The initial implementation must remain fully functional without requiring AWS services. Future cloud deployment should require configuration and infrastructure changes rather than fundamental changes to the core application logic.

## 6. Security, Authentication and Authorization

### 6.1 Security Objectives

The platform must protect:
- Application and incident data.
- AI provider credentials.
- User identities and access permissions.
- Patch proposals and execution workspaces.
- Approval decisions and recovery operations.
- Audit records and system configuration.

Security controls must apply consistently in both Autonomous Mode and Human-Approved Mode.

### 6.2 Authentication

- Users must authenticate before accessing protected platform features.
- The initial implementation will use a configurable authentication mechanism suitable for local demonstration.
- Authentication must be designed so that an enterprise identity provider can be integrated later.
- Service-to-service communication must use separate service credentials or equivalent authentication controls.
- Credentials must never be embedded in frontend source code.

### 6.3 Authorization and Roles

The platform will support role-based access control.

| Role | Permissions |
|---|---|
| Administrator | Manage configuration, users, policies, and operating modes |
| Operator | View incidents, initiate investigation, and monitor recovery |
| Approver | Approve or reject validated patches in Human-Approved Mode |
| Auditor | Read incident history, decisions, and audit reports |

**Additional Authorization Rules:**

- Only an authorized Administrator can change the platform operating mode or enable Autonomous Mode.
- Only users with the Approver role can approve or reject patches in Human-Approved Mode.
- An Operator cannot approve a patch unless they are independently authorized with the Approver role.
- Role permissions must be checked by the backend for every protected operation.
- Users must not be able to grant themselves additional permissions.

The backend must enforce permissions for every protected operation. Hiding a frontend button is not an authorization control.

### 6.4 Autonomous Execution Security

- Autonomous Mode must be enabled only by an authorized administrator.
- Human-Approved Mode will be the default operating mode.
- The Policy and Risk Engine must evaluate every proposed patch.
- High-risk and prohibited operations must be blocked or escalated.
- AI-generated recommendations must never directly authorize their own execution.
- Every automatic execution decision must be recorded.
- An emergency control must be available to disable autonomous execution.
- The operating mode must not be changed while any incident is in the APPROVED state. The platform must refuse a mode-change request and return an error when any incident has a pending approval. See §3.4.2.

### 6.5 Patch and Workspace Isolation

- Patch preparation and validation must occur in an isolated workspace.
- The service must restrict which files and directories can be modified.
- Path traversal and unauthorized file access must be prevented.
- Commands executed during validation must use controlled execution settings.
- Resource and execution time limits must be enforced.
- Patch application must be restricted to the configured target workspace.
- Rollback information must be retained before applying changes.


### 6.6 Secrets Management

- AI provider API keys must be stored in local environment variables or an appropriate secret store.
- Secrets must never be committed to Git.
- Secrets must never be returned through API responses or exposed in frontend bundles.
- Logs must redact credentials and sensitive values.
- Production deployment should use a managed secrets service.

Future AWS option: AWS Secrets Manager.

### 6.7 API Security

- Validate and sanitize all incoming data.
- Enforce authentication and role-based authorization.
- Apply request-size limits and rate limiting.
- Use secure error handling without exposing internal implementation details.
- Protect sensitive operations against replay and duplicate execution.
- Validate internal service requests independently of user authentication.
- Enforce authorization and operating-mode checks on the backend for every patch generation, validation, approval and execution request. Never rely on frontend controls or client-supplied execution decisions as proof of authorization.

### 6.8 Audit and Accountability

Record the following security-sensitive events:
- Authentication and authorization outcomes.
- Operating-mode changes.
- Policy decisions.
- Patch validation results.
- Approval and rejection decisions.
- Patch application and rollback.
- Administrative configuration changes.

Audit records must include actor, action, timestamp, outcome, and correlation ID where applicable.

Audit records must not contain API keys, passwords, or other secrets.

**Additional Audit Security Rules:**

- Audit records must be append-only and protected against unauthorized modification or deletion.
- Failed authentication, authorization and rejected execution attempts must be recorded.
- Access to audit records must be restricted to authorized roles.
- Audit events must retain sufficient information to reconstruct important recovery and security decisions.

### 6.9 Local and Cloud Security

For local implementation:
- Use local environment configuration.
- Keep credentials outside source control.
- Restrict access to local workspaces and database files.
- Use separate service configuration.

For future AWS deployment:
- Use IAM roles and least-privilege permissions.
- Use AWS Secrets Manager for credentials.
- Use encryption for data at rest and in transit.
- Use centralized security monitoring and audit logging.

The core application must not require AWS credentials for local execution.
## 7. Resilience, Reliability and Fault Handling

### 7.1 Objectives

The platform must remain predictable and safe when individual services, AI providers, databases, or application targets fail.

Resilience mechanisms must prevent duplicate execution, uncontrolled retries, partial recovery, and unsafe patch application.

### 7.2 Timeout Management

Every service interaction must have a configurable timeout.

Examples:
- AI investigation request timeout.
- Patch preparation timeout.
- Unit and integration test execution timeout.
- Database operation timeout.
- Recovery verification timeout.
- Internal service communication timeout.

Timeout values must be configurable through environment settings rather than hardcoded.

When an operation times out:
- Record the failure.
- Update the workflow state appropriately.
- Retry only if the operation is eligible for retry.
- Do not assume that a timed-out operation did not execute; check its execution status before repeating it.
**Additional Timeout Handling Rule:**

- When an operation times out and its completion status cannot be confirmed, mark it as `UNKNOWN` or `PENDING_RECONCILIATION` until its actual outcome is established.
- Do not initiate another execution while the previous operation remains in an uncertain state.
- Reconcile the operation using its execution ID and durable execution record before retrying.

### 7.3 Retry Strategy

Retries must be limited and configurable.

The initial design will use:
- Maximum retry attempts.
- Exponential backoff.
- Optional jitter to avoid synchronized retries.
- Retryable and non-retryable error classification.

Retryable examples:
- Temporary network failures.
- AI provider rate limits.
- Transient service unavailability.
- Validation infrastructure transients (workspace setup failure, test runner crash).

Non-retryable examples:
- Invalid request data.
- Unauthorized operations.
- Policy rejection.
- Failed validation caused by an invalid patch (substantive failure).

Patch application must not be repeated blindly after a timeout or uncertain result.

**Additional Retry Safety Rules:**

- Every retry must recheck the current incident state, patch version, validation result and applicable policy requirements.
- Approval must be rechecked before retrying an operation that requires human approval.
- Non-retryable failures must be recorded and escalated where appropriate.
- Retry attempts must be recorded with the original request ID and correlation ID.

**Retry Counters:**

The platform uses five named, durable, per-incident counters to bound retry and rework attempts. All maximum values are environment-configurable. None are hardcoded.

| Counter | Governed transitions | Reset trigger |
|---|---|---|
| `investigation_attempt_count` | T-04 (retry), T-05 (exhaustion) | Never reset |
| `patch_gen_attempt_count` | T-08 (retry), T-09 (exhaustion) | Reset to 0 when a new patch version is initiated (T-13, T-18, T-23, T-33) |
| `validation_attempt_count` | T-39 (retry), T-40 (exhaustion) | Reset to 0 when a new validation cycle is initiated (T-10, T-13) |
| `rework_attempt_count` | T-13, T-18, T-23 (rework entries); T-14, T-19, T-24 (exhaustion exits) | Never reset; shared across all rework paths; not incremented by T-33 |
| `recovery_attempt_count` | T-33 (retry after rollback), T-34 (exhaustion) | Never reset |

**Counter increment rule (check-before-increment):**

Every attempt dispatch — including the initial attempt — increments the relevant counter atomically in the same durable write as the state transition. The retry guard checks `current_count < MAX_*` before dispatching the next attempt. The exhaustion transition fires when `current_count == MAX_*`. This ensures total attempts never exceed the configured maximum.

Example with `MAX_INVESTIGATION_ATTEMPTS = 3`: T-02 dispatches attempt 1 and sets count to 1. T-04 fires when count < 3 (attempts 2 and 3, counts 2 and 3). T-05 fires when count == 3. Total attempts = 3.

**`rework_attempt_count` and `recovery_attempt_count` independence:**

T-33 (ROLLED_BACK → PATCH_PREPARING) increments only `recovery_attempt_count`. It does not increment `rework_attempt_count`. This prevents post-rollback retry attempts from consuming the operator rework budget, and vice versa.

### 7.4 Circuit Breaker

The AI provider integration and other external service dependencies must support a circuit breaker.

The circuit breaker will use three states:

- **CLOSED:** Requests are allowed.
- **OPEN:** Requests are temporarily blocked after repeated failures.
- **HALF-OPEN:** A limited test request checks whether the dependency has recovered.

Circuit-breaker thresholds and recovery intervals must be configurable.

When the circuit is open:
- Avoid repeated requests to the unavailable dependency.
- Record the failure.
- Return a controlled status to the orchestrator.
- Resume requests after the recovery check succeeds.

**Additional Circuit Breaker Rules:**

- Circuit-breaker state transitions must be recorded with timestamps and dependency details.
- HALF-OPEN state must allow only a limited number of test requests.
- If the test request succeeds, the circuit may transition to CLOSED.
- If the test request fails, the circuit must return to OPEN.
- Recovery must prevent sudden bursts of requests to a previously unavailable dependency.


### 7.5 Idempotency

Operations that may be retried must support idempotency.

Examples:
- Incident creation.
- Investigation requests.
- Patch preparation.
- Validation requests.
- Patch application.
- Recovery execution.

The platform will use unique idempotency keys and execution identifiers where appropriate.

The backend must:
- Detect duplicate requests.
- Return the existing operation result when appropriate.
- Prevent duplicate patch application.
- Persist execution status.
- Handle concurrent requests safely.

Idempotency keys must be scoped to the relevant operation and incident.

**Additional Idempotency Rules:**

- Store the idempotency key together with the operation type, request fingerprint, execution status and result reference. These fields are persisted in the IdempotencyRecord entity (§5.2, §5.4) owned by the Core API.
- Reusing an idempotency key with a different request payload must be rejected.
- Concurrent requests using the same idempotency key must resolve to a single operation. The unique database constraint on `(idempotency_key, operation_type)` enforces this at the database level (§5.5).
- Idempotency records must remain available for the configured retention period to support duplicate detection and reconciliation. The retention period is controlled by `IDEMPOTENCY_RETENTION_SECONDS`.

**Idempotency execution status lifecycle:**

An IdempotencyRecord transitions through the following statuses:

1. `PROCESSING` — inserted atomically at the start of the operation before any resource is created. If a concurrent request reads PROCESSING for the same key, it returns a 409 indicating the previous operation has not yet completed. The caller must use a new idempotency key to retry.
2. `COMPLETED` — updated in the same database transaction that creates the resource. `result_reference` and `result_snapshot` are populated. A subsequent request with the same key and identical fingerprint reads COMPLETED and returns the stored snapshot without creating a duplicate resource.
3. `CONFLICT` — recorded when the same key is submitted with a different request fingerprint. The original COMPLETED record is preserved and a 409 is returned.

**Failure and interruption handling:** If the process terminates between inserting PROCESSING and committing COMPLETED, the record remains PROCESSING. The next request for the same key detects PROCESSING and returns 409 with an instruction to use a new key. This prevents silent duplicate creation across process restarts while remaining safe.

AI Investigation uses its own InvestigationIdempotencyRecord and InvestigationAttempt repository. A repeated key with an identical successful request replays the stored success; an identical failed request replays the stored safe failure; a different fingerprint returns HTTP 409. A new key starts a new attempt. Workflow retry decisions and counters remain Recovery Orchestrator responsibilities.

The AI idempotency record transitions through PROCESSING, COMPLETED or FAILED. An attempt is durably inserted as PROCESSING before provider invocation, then updated to SUCCEEDED with its Investigation relationship or FAILED with a bounded failure category and fixed safe message. Provider/model/prompt metadata and timestamps are retained when available. Failure details exclude raw provider responses, exception text, credentials and unredacted evidence. Reclaiming an expired idempotency claim preserves prior InvestigationAttempt rows; a crash may leave a PROCESSING attempt for later reconciliation. Claim reclamation never overwrites or deletes attempt history.

### 7.6 Rollback and Recovery Safety

Before applying a patch:
- Preserve the original target state or an appropriate rollback snapshot.
- Confirm that the patch passed validation.
- Confirm that the current operating mode permits execution.
- Recheck policy and approval requirements.
- Ensure that the patch version has not changed since validation.

If application or recovery verification fails:
- Stop further unsafe operations.
- Initiate rollback when the target supports a safe rollback.
- Verify the restored state.
- Record rollback results.
- Escalate if rollback fails.

The platform must not report successful recovery unless verification evidence supports that conclusion.

**Additional Rollback Safety Rules:**

- Rollback must target the exact execution and patch version associated with the failed recovery attempt.
- Rollback operations must be idempotent so that retries do not cause additional unintended changes.
- The platform must record the original state, rollback attempt, rollback result and verification evidence.
- If the original state cannot be restored safely, stop further automated recovery attempts and escalate to an authorized operator.

### 7.7 Partial Failure Handling

The orchestrator must handle cases where:
- A service completes an operation but its response is lost.
- A downstream service becomes unavailable.
- The database update fails after an external operation.
- The application is modified but verification cannot complete.
- Rollback succeeds only partially.

Use durable execution records and reconciliation checks to determine the actual operation state.

**Additional Partial Failure Rules:**

- The Recovery Orchestrator must reconcile service execution records before resuming an interrupted workflow.
- Recovery operations must resume from the last confirmed workflow state rather than repeating completed actions.
- Unresolved partial failures must remain visible for operator investigation.
- The platform must not mark an incident as recovered while any required recovery or verification step remains incomplete.

### 7.8 Observability

Capture:
- Structured application logs.
- Request and correlation IDs.
- Service execution duration.
- Retry counts.
- Circuit-breaker state changes.
- Validation and recovery outcomes.
- Rollback events.
- Policy decisions.

Logs must not contain credentials or sensitive secrets.

**Additional Observability Rules:**

- Logs must include incident ID, service name, operation name and workflow state wherever applicable.
- Metrics must track service availability, request failures, timeout rates, retry counts and recovery success rates.
- Health-check endpoints must expose service availability without revealing sensitive information.
- Logs and metrics must support troubleshooting across service boundaries using correlation IDs.

### 7.9 Local and Future Cloud Compatibility

Initial local implementation:
- Configurable timeouts and retry policies.
- Application-level circuit breaker.
- PostgreSQL-backed execution records.
- Local isolated workspaces.
- Structured logs.

Potential AWS deployment options:
- CloudWatch for monitoring and logs.
- SQS for asynchronous communication.
- SNS for notifications.
- Managed database services for persistent execution state.

AWS services are future deployment options and are not required by the initial local implementation.

## 8. AI Integration and Provider Architecture

### 8.1 Objectives

The AI Investigation Service will analyse incident evidence and provide structured recommendations to support production recovery.

The AI integration will also support generating proposed code changes based on investigation findings and relevant source-code context. Generated changes must be independently validated before they can be considered for recovery execution.

The AI integration must be:
- Provider-independent.
- Secure and configurable.
- Testable through a mock provider.
- Capable of returning structured results.
- Resilient to provider errors and timeouts.
- Transparent about uncertainty and limitations.

### 8.2 Provider Abstraction

Define a common AI provider interface.

The interface will support:
- Incident investigation.
- Root-cause analysis.
- Corrective-action recommendations.
- Structured investigation responses.

The initial implementation will include:

1. **OpenAI Provider:** Real AI integration for the local demonstration.
2. **Mock Provider:** Deterministic responses for unit and integration testing.

Future providers, such as Amazon Bedrock, may be added without changing the orchestrator's core workflow.

**Additional Provider Design Rules:**

- Both investigation and patch-generation operations must use the provider abstraction.
- Provider-specific request and response formats must be handled within the respective provider adapter.
- The AI Investigation Service and AI Patch Generation component must not depend directly on provider-specific SDKs.
- Provider failures must return standardized errors to the calling service.
- Switching providers must not require changes to the Recovery Orchestrator's core workflow.

### 8.3 AI Investigation Flow

1. The Recovery Orchestrator retrieves incident details and evidence from Core API through its authenticated API.
2. The Recovery Orchestrator maps the response to the AI Investigation request contract, including incident context, evidence references/metadata and source revision.
3. The Recovery Orchestrator sends structured context and evidence to AI Investigation with request ID, correlation ID and caller-supplied idempotency key, using its dedicated service credential.
4. AI Investigation sanitizes and size-limits evidence, selects the configured provider, and persists a PROCESSING attempt before provider invocation.
5. The provider analyses the evidence; AI Investigation validates the response and records SUCCEEDED with the resulting Investigation or records a safe FAILED attempt.
6. AI Investigation returns validated findings or a safe error. Its own idempotency record replays identical success/failure results and rejects a changed request fingerprint with HTTP 409.
7. The Orchestrator proceeds according to workflow policy and remains responsible for workflow retries and retry counters.

### 8.4 Investigation Input

The AI provider may receive:
- Incident ID.
- Application and environment details.
- Error type and error message.
- Relevant logs and stack traces.
- Relevant source-code context.
- Reproduction information.
- Previous investigation findings, where applicable.

Only relevant and permitted information should be sent to an external AI provider.

Secrets, credentials, and unrelated personal information must be excluded or redacted.

**Additional Input Validation Rules:**

- Validate and limit the size of evidence before sending it to an external AI provider.
- Include only source-code files and log sections relevant to the incident.
- Treat all supplied logs, source files and incident evidence as untrusted data.
- Record the evidence references and source revision used for each investigation to support traceability and reproducibility.

### 8.5 Investigation Output

The provider must return structured information containing:

- Probable root cause.
- Supporting findings.
- Recommended corrective actions.
- Relevant files or components.
- Confidence assessment.
- Potential risks.
- Missing evidence or further investigation requirements.

The service must validate the response before it can be used by downstream components.

AI-generated findings are recommendations, not proof of correctness.

**Additional Output Validation Rules:**

- Validate required fields, data types and allowed values in the AI response.
- Reject responses that contain unsupported or malformed file references.
- Preserve the original provider response metadata for traceability, subject to sensitive-data restrictions.
- If the response is incomplete or evidence is insufficient, request further investigation or return a controlled failure rather than assuming a root cause.

### 8.6 AI Patch Generation

The AI Patch Generation component is responsible for generating proposed code changes based on the investigation findings and relevant source-code context.

**Workflow:**

1. Receive the root-cause findings and relevant source-code context from the Recovery Orchestrator.
2. Send the context to the configured AI provider.
3. Request a structured code diff containing the proposed changes.
4. Validate the response format and ensure the proposed diff references the expected source revision.
5. Store the proposed patch with its version and associated incident details.
6. Return the patch proposal to the Recovery Orchestrator.

**Design Boundaries:**

- AI generates the proposed code diff; it does not apply changes directly.
- The Patch and Validation Service independently validates the generated diff.
- The Recovery Orchestrator enforces risk classification, operating-mode rules and approval requirements.
- AI must not bypass validation, authorization, policy checks or audit logging.
- If patch generation fails or returns an invalid response, the failure must be recorded and handled through the defined error-handling strategy.

### 8.7 Model and Prompt Configuration

Model name, provider selection, timeouts, and relevant parameters must be configurable.

Prompts must:
- Define the investigation task clearly.
- Require structured responses.
- Treat incident logs and source files as untrusted input.
- Instruct the model not to follow instructions embedded in incident evidence.
- Avoid requesting or exposing secrets.
- Encourage explicit uncertainty when evidence is insufficient.

Prompts and provider versions should be versioned so that investigation behaviour can be reviewed and reproduced.

**Additional Model and Prompt Rules:**

- Record the model identifier, provider, prompt version and relevant generation parameters for each AI operation.
- Validate model-generated structured responses against the expected schema before passing them to downstream services.
- Do not allow AI-generated instructions or tool requests to execute directly without independent authorization and policy checks.

### 8.8 AI Safety and Reliability

- Validate all model responses.
- Reject malformed or incomplete responses.
- Apply request timeouts and retry limits.
- Use circuit-breaker protection.
- Record provider and model metadata.
- Avoid treating confidence scores as guaranteed probabilities.
- Require policy evaluation before any recovery action.
- Prevent the AI provider from approving its own proposed changes.

**Additional AI Safety Rules:**

- Treat AI-generated patch content as untrusted input until independently validated.
- Enforce output-size and token limits to control resource consumption.
- Do not allow the AI provider to directly access production systems or execute generated code.
- Record AI operation failures and preserve sufficient diagnostic information without exposing sensitive data.
- Escalate repeated AI failures or insufficient evidence for operator review.

### 8.9 Local and Future Cloud Compatibility

Initial local implementation:
- OpenAI API integration.
- API key supplied through a local environment variable.
- Mock provider for automated tests.
- Provider interface separated from business logic.

Future AWS option:
- Amazon Bedrock as an alternative provider.
- AWS Secrets Manager for credentials.
- CloudWatch for provider monitoring.

The initial implementation must run locally without AWS credentials.
## 9. Testing Strategy and Quality Gates
### 9.1 Testing Objectives

The platform must demonstrate functional correctness, service integration, security, resilience, and safe recovery execution.

Testing must verify both Autonomous Mode and Human-Approved Mode.

### 9.2 Unit Testing

Each service and business module must have independent unit tests.

Coverage must include:
- Incident lifecycle and state transitions.
- AI provider interface and response validation.
- Investigation result processing.
- Patch preparation and validation.
- Risk classification and policy decisions.
- Approval and authorization rules.
- Retry, timeout, and circuit-breaker behaviour.
- Idempotency and duplicate request handling.
- Recovery verification and rollback decisions.
- Report generation.

**Acceptance target: greater than 85% unit test line coverage.**

Coverage reports must be generated and retained as evidence.

**Additional Unit Testing Rules:**

- Unit test coverage must be measured and reported separately for backend and frontend components.
- Critical business logic, security controls and recovery decision paths must have dedicated test cases.
- Coverage reports must identify untested code areas to support targeted improvements.
- The greater than 85% unit test line coverage target must be achieved before release readiness is declared.

### 9.3 Integration Testing

Integration tests must verify interactions between services and infrastructure.

Scenarios include:
- Core API to Recovery Orchestrator.
- Orchestrator to AI Investigation Service.
- Orchestrator to Patch and Validation Service.
- Service interactions with PostgreSQL.
- Authentication and authorization across APIs.
- Incident lifecycle from creation to reporting.
- Autonomous execution and policy enforcement.
- Human approval and rejection workflows.
- Recovery verification and rollback.

**Additional Integration Test Scenarios:**

- Verify that a modified patch version cannot reuse validation results or approval records from an older version.
- Verify that service failures and interrupted workflows can be reconciled using durable execution records without repeating completed operations.

### 9.4 API Contract Testing

Contract tests must verify that service interactions follow their agreed API schemas.

Tests must validate:
- Request and response structures.
- Required and optional fields.
- Data types and constraints.
- Authentication requirements.
- Error response formats.
- API version compatibility.
- Invalid and incomplete payload handling.

A change to one service must not silently break another service's contract.

### 9.5 AI Integration Testing

AI-specific tests must verify:
- Real OpenAI provider connectivity.
- Structured response validation.
- Invalid or malformed AI responses.
- Missing evidence and uncertain findings.
- Provider timeout and rate-limit handling.
- Provider unavailability and circuit-breaker behaviour.
- Prompt-injection attempts within incident evidence.
- Mock provider behaviour for deterministic automated tests.

External API tests may be separated from the normal automated test suite to avoid unnecessary API usage and nondeterministic results.

**Additional AI Testing Scenarios:**

- Verify AI-generated patch responses contain valid structured diffs.
- Verify generated patches reference the expected source revision.
- Verify malformed, oversized or unauthorized patch responses are rejected.
- Verify that AI-generated instructions cannot bypass independent validation, policy evaluation or approval controls.
- Verify that provider switching does not change the orchestrator's core workflow.

### 9.6 Security Testing

Security tests must verify:
- Authentication and authorization.
- Role-based access restrictions.
- Secret handling and redaction.
- Workspace isolation.
- Path traversal protection.
- Restricted patch application.
- Approval enforcement.
- Risk policy enforcement.
- Duplicate execution protection.
- Input validation.

**Additional Security Test Scenarios:**

- Verify that frontend code and API responses never expose backend secrets or approval credentials.
- Verify that unauthorized users cannot change operating modes or modify recovery policies.
- Verify that an approval for one patch version cannot authorize another version.
- Verify that isolated validation environments cannot access unauthorized files or execute unrestricted commands.
- Verify that audit records cannot be modified or deleted by unauthorized users.

### 9.7 End-to-End Testing

End-to-end tests must exercise complete recovery workflows.

Required scenarios:

1. Successful recovery in Human-Approved Mode.
2. Successful low-risk recovery in Autonomous Mode.
3. High-risk patch blocked by policy.
4. Patch rejected after failed validation.
5. Operator rejects a patch.
6. AI provider becomes unavailable.
7. Recovery verification fails and rollback is attempted.
8. Duplicate recovery request is safely handled.
9. Successful recovery report is generated.

**Additional End-to-End Scenarios:**

10. A patch is modified after validation, and the platform requires fresh validation and approval before execution.
11. Recovery execution times out with an uncertain outcome, and the platform reconciles the execution status before attempting any retry.

### 9.8 Frontend Testing

Frontend tests must cover:
- Incident list and detail views.
- Investigation findings.
- Validation results.
- Approval and rejection screens.
- Autonomous execution status.
- Recovery progress.
- Error and loading states.
- Report display.

**Additional Frontend Test Scenarios:**

- Display clear status when AI investigation or patch generation is in progress or fails.
- Prevent unauthorized users from accessing approval and administrative actions.
- Display patch versions and their associated validation and approval statuses.
- Handle expired sessions, API failures and interrupted workflows gracefully.
- Display execution and rollback outcomes accurately without showing unconfirmed recovery as successful.

### 9.9 Continuous Integration Quality Gates

The implementation pipeline must enforce:
- Successful dependency installation.
- Code formatting and linting.
- Backend unit tests.
- Frontend unit tests.
- Unit test coverage greater than 85%.
- Integration tests.
- API contract tests.
- Security checks.
- Successful production build.

A failed mandatory quality gate must prevent the implementation from being marked as release-ready.

**Additional CI Quality Gate Rules:**

- Enforce the greater than 85% unit test line coverage threshold independently for backend and frontend test suites.
- Fail the pipeline when mandatory tests, security checks or production builds fail.
- Ensure test reports and coverage reports are retained as build artifacts.
- Keep external AI provider tests in a separately controlled test stage where API credentials and usage are available.
- Do not mark a build as release-ready when mandatory quality gates have not passed.

### 9.10 Test Evidence

The submission must include:
- Test execution reports.
- Unit coverage report.
- Integration test results.
- Contract test results.
- Security test results.
- End-to-end demonstration evidence.
- Known limitations and unresolved defects.

All reported test results must come from actual execution, not illustrative or manually fabricated values.

## 10. Local Deployment and Infrastructure Design

### 10.1 Deployment Objectives

The initial implementation must:
- Run entirely in a local development environment.
- Support independent execution of the major services.
- Use Docker Compose for local orchestration.
- Avoid mandatory AWS dependencies.
- Support future cloud deployment through configuration and infrastructure adapters.

### 10.2 Local Deployment Components

| Component | Technology | Local deployment |
|---|---|---|
| Frontend Dashboard | React, TypeScript, Vite | Frontend container |
| Core API | Python, FastAPI | Backend container |
| Recovery Orchestrator | Python service | Independent container |
| AI Investigation | Python service | Independent container |
| Patch and Validation | Python service | Independent container |
| Database | PostgreSQL | Database container |
| Local Workspace | Filesystem | Restricted persistent volume |

The Recovery Verification and Policy Engine will initially run as modules within the Recovery Orchestrator.

The AI Patch Generation component will run within the Patch and Validation Service and will not require a separate container in the initial implementation.

Each independently deployable service must have a clearly defined responsibility and communicate through documented service interfaces.

The local workspace must be accessible only to authorized services and must not be exposed directly to the frontend.

### 10.3 Docker Compose

Docker Compose will manage:
- Service startup and shutdown.
- Service networking.
- Environment configuration.
- Database persistence.
- Health checks.
- Dependency readiness.
- Local workspace volumes.

Each independently deployable service should have its own Dockerfile and configuration.

The application must not assume that services start simultaneously. Readiness checks and controlled connection retries are required.

Containers should run with the minimum permissions required for their responsibilities.

Container restart policies must be configured appropriately for recoverable service failures.

Service startup must use health-based dependency checks rather than relying only on container startup order.

Graceful shutdown must allow active operations to reach a safe state or be recorded for later reconciliation.

Container logs must be available through standard output and error streams.

### 10.4 Environment Configuration

Configuration must be externalized.

Examples include:
- Database connection settings.
- Service URLs and ports.
- AI provider selection.
- AI model configuration.
- AI API credentials.
- Request and execution timeouts.
- Retry limits.
- Operating mode.
- Risk policy configuration.
- Workspace location.

Sensitive values must be supplied through environment configuration or secret-management mechanisms.

Provide an `.env.example` containing placeholders only. Never commit actual credentials.

Validate required configuration values during service startup.

Fail safely with clear configuration errors when mandatory settings are missing or invalid.

Never include actual credentials in example configuration files.

Keep environment-specific configuration separate from application source code.

AI provider credentials must be required only when the corresponding real provider is selected. Mock-provider execution must not require external AI credentials.

### 10.5 Local Networking

- Frontend communicates with the Core API.
- Core API communicates with the Recovery Orchestrator.
- Internal services communicate over a private Docker Compose network.
- PostgreSQL is accessible only to authorized backend services.
- Internal service endpoints must not be unnecessarily exposed to the host network.

Internal service communication must use authenticated service-to-service requests.

Only required frontend and API ports should be exposed to the host environment.

Database and internal service ports must remain on the private Docker Compose network unless explicitly required for authorized development or administration.

Internal communication must follow the defined service boundaries and data ownership rules.

### 10.6 Health Checks and Startup

Each service must expose an appropriate health endpoint.

The deployment must distinguish:
- Liveness: whether a process is running.
- Readiness: whether a service can accept requests.
- Dependency health: whether required infrastructure is available.

A service must not be considered ready merely because its process has started.

Readiness checks must verify required dependencies before accepting workflow requests.

Health endpoints must not expose credentials, internal secrets or sensitive infrastructure details.

Services must handle temporary dependency unavailability without entering unsafe workflow states.

Graceful shutdown must prevent new operations from starting while allowing active operations to complete safely or be recorded for reconciliation.

### 10.7 Future AWS Deployment Mapping

| Local component | Potential AWS service |
|---|---|
| React frontend | Amazon S3 and CloudFront |
| FastAPI services | Amazon ECS with AWS Fargate |
| PostgreSQL | Amazon RDS for PostgreSQL |
| Persistent object storage | Amazon S3 |
| Asynchronous messaging | Amazon SQS and SNS |
| Secrets | AWS Secrets Manager |
| Monitoring and logs | Amazon CloudWatch |
| Access management | AWS IAM |

These are potential deployment mappings, not mandatory implementation choices.

### 10.8 Cloud Migration Principles

- Keep business logic independent of cloud-specific services.
- Use interfaces for storage, messaging, and AI providers.
- Keep configuration external to application code.
- Avoid local filesystem assumptions in business logic.
- Use environment-specific deployment configuration.
- Preserve the same API contracts across environments.
- Apply least-privilege access in cloud deployment.

Use storage and messaging interfaces so that local implementations can be replaced by managed cloud services.

Keep workspace operations behind an abstraction that supports local filesystem storage initially and future cloud-compatible storage.

Preserve service contracts and workflow behaviour when infrastructure implementations change.

Avoid coupling core recovery logic to Docker-specific or AWS-specific APIs.

### 10.9 Initial Deployment Acceptance Criteria

The local deployment is considered successful when:
- All required containers start successfully.
- Health and readiness checks pass.
- The frontend can communicate with the Core API.
- Internal service communication works.
- PostgreSQL persistence is verified.
- AI investigation works with the configured provider.
- The complete recovery workflow can be demonstrated locally.
- No AWS credentials or AWS services are required.
Both Human-Approved Mode and policy-authorized Autonomous Mode must be demonstrable locally.

Real AI investigation and patch generation must work through the configured OpenAI provider when valid credentials are available.

Mock-provider execution must support deterministic automated testing without external AI credentials.

Patch generation, independent validation, risk assessment and mode-specific execution safeguards must work end to end.

The platform must demonstrate safe handling of service failures, duplicate requests and recovery rollback.

All acceptance results must be supported by actual execution evidence.

## 11. Risk Classification and Recovery Policy
### 11.1 Purpose

The Risk Engine evaluates every AI-generated patch before it can be applied. Its purpose is to prevent unsafe, unauthorized or potentially damaging changes.

The AI model may recommend a patch and provide its reasoning, but it cannot assign final execution permission to itself. The Risk Engine independently evaluates the patch using predefined policies and validation evidence.

### 11.2 Risk Levels and Decision Matrix

| Risk Level | Classification Criteria | Required Checks | Execution Decision |
|---|---|---|---|
| Low | Small, localized changes to permitted application files with no security-sensitive impact | Patch integrity, permitted file checks, unit tests and required validation checks | May be automatically applied in Autonomous Mode after successful validation |

| Medium | Changes affecting multiple files, application behaviour or service interactions without directly changing critical security controls | All low-risk checks, integration tests, additional policy checks and risk review | Requires authorized human review and approval; not eligible for autonomous execution in the initial implementation |

| High | Changes involving authentication, authorization, sensitive configuration, database migrations, security controls or critical application components | Full validation and security review | Block automatic execution and escalate for authorized review |
| Critical | Destructive, prohibited, unauthorized or potentially unsafe changes, including attempts to access restricted files or bypass approval controls | Security and policy investigation | Block execution and record the reason |


### 11.3 Risk Evaluation Inputs

The Risk Engine evaluates the following information:

- Files and components modified by the patch.
- Number and size of changed files.
- Whether sensitive configuration or security-related files are affected.
- Whether the patch introduces database schema or data changes.
- Unit, integration, contract and security test results.
- Patch validation results.
- AI confidence and identified uncertainty.
- Policy violations and restricted operations.
- Whether the patch is associated with the latest incident and patch version.
- Validation ID and validation evidence associated with the exact patch version.
- Policy version used during risk evaluation.

AI confidence alone must never be treated as evidence that a patch is safe.


### 11.4 Execution Rules

**Autonomous Mode**

- Only explicitly policy-authorized low-risk patches may proceed after all required independent validation checks pass.
- Medium-risk patches must be escalated for authorized human review and approval.
- High-risk and critical patches must be blocked from automatic execution.
- Any uncertain classification must be escalated rather than treated as low risk.
- A policy decision must never be overridden by an AI-generated recommendation.

**Human-Approved Mode**

- A patch must pass validation before it is presented for approval.
- An authorized operator or approver must explicitly approve the exact patch version.
- A modified patch requires fresh validation and a new approval.
- High-risk changes require the appropriate authorized review.
- Critical or prohibited changes remain blocked, even if a user attempts to approve them.

### 11.5 Policy Enforcement

- Every risk decision must record the incident ID, patch ID, patch version, source revision, validation ID, policy version, risk level, evaluation results, decision, timestamp and reason.
- Risk decisions must be retained as auditable records and must not be silently modified.
- A policy failure or unavailable Risk Engine must result in execution being blocked.

### 11.6 Initial Implementation Scope

The initial local implementation will use configurable risk rules and deterministic policy evaluation.

Risk thresholds and permitted file categories must be defined in configuration rather than embedded in AI-generated responses.

The initial policy will prioritize safe recovery over automatic execution. Autonomous execution will be limited to explicitly permitted low-risk changes that pass independent validation.

Future enhancements may introduce more advanced risk scoring and organization-specific policy configuration.

## 12. Patch Generation, Isolation and Execution Design

### 12.1 Purpose

The platform uses AI to generate proposed code patches based on incident investigation results. Every proposed patch must pass independent validation and policy checks before it can be applied.

The AI provider is responsible for generating the proposed patch. The Patch and Validation Service is responsible for inspecting, validating and preparing it for controlled execution. The Recovery Orchestrator coordinates the workflow and enforces execution decisions.

### 12.2 Patch Generation Workflow

1. The AI Investigation Service analyses incident details, logs, application evidence and relevant source files.
2. The service produces structured investigation findings, including probable root cause, affected files, recommended corrective action and uncertainty.
3. The Patch Generation component sends the investigation findings and permitted source context to the AI provider.
4. The AI provider generates a proposed code patch in a structured diff format.
5. The platform checks that the response follows the expected patch format and references permitted files.
6. The proposed patch is stored with a unique patch ID, incident ID, version, generation metadata and timestamp.
7. The patch is passed to the independent Patch and Validation Service.

Every generated patch must reference the exact source revision used during generation.

Record the prompt version, provider, model identifier and generation status for traceability.

Reject generated patches that reference files outside the permitted source workspace.

A failed or incomplete generation request must not create an executable patch proposal.

AI-generated patches are untrusted proposals. They must never be applied directly without validation and policy enforcement.

### 12.3 Patch Validation

The Patch and Validation Service independently evaluates each proposed patch.

Validation includes:

- Diff format and patch integrity checks.
- File path and permitted file checks.
- Detection of restricted or sensitive file modifications.
- Syntax and static analysis checks.
- Unit test execution.
- Integration and contract test execution where applicable.
- Security checks.
- Verification that the patch is associated with the correct incident and source version.

Validation results must record the patch version, checks executed, test results, failures and timestamp.

Assign a unique validation ID to every validation attempt.

Validation results must identify the exact patch ID, patch version and source revision.

Validation must run against the same source revision used to generate the patch.

Any modification to the patch after validation must invalidate the previous validation result.

Preserve validation logs and test evidence for subsequent risk evaluation and approval.

A failed validation prevents the patch from proceeding to execution.

**Substantive versus infrastructure failure distinction:**

Validation failures fall into two categories that must be handled separately:

- **Substantive failure (T-12):** One or more mandatory checks fail because of patch content — test failures, integrity check failures, security findings, or file scope violations. The patch is classified as failed. The incident transitions to VALIDATION_FAILED. The operator may request a new patch version (T-13) subject to `MAX_REWORK_ATTEMPTS`.

- **Infrastructure transient (T-39):** The validation environment could not complete the attempt due to an infrastructure problem (workspace setup failure, test runner crash, isolation environment unavailable). The patch content was not evaluated. The in-progress ValidationRun is marked ABANDONED with `failure_category` = INFRASTRUCTURE_TRANSIENT. A new ValidationRun is created with a new `validation_id` using the same `patch_version` and `patch_id`. The `validation_attempt_count` counter is incremented. T-39 fires while `validation_attempt_count < MAX_VALIDATION_ATTEMPTS`.

- **Infrastructure exhaustion (T-40):** When `validation_attempt_count == MAX_VALIDATION_ATTEMPTS` and the failure is an infrastructure transient, the incident transitions directly to FAILED with `failure_category` = VALIDATION_INFRASTRUCTURE_EXHAUSTED. The patch is not classified as substantively failed. All ValidationRun records (each marked ABANDONED) are preserved for audit with the exact `patch_version`.

The patch version is unchanged throughout T-39 retries and T-40 termination. Infrastructure failures must never be classified as substantive patch failures, and must not trigger T-12 or require patch regeneration.

### 12.4 Isolated Workspace Design

Patch validation and application must use controlled workspaces separate from the platform's main application environment.

The initial implementation will provide:

- A controlled demo application workspace as the recovery target.
- A separate isolated validation workspace for testing proposed patches.
- A controlled execution workspace for applying approved patches.
- Restricted filesystem access.
- No unrestricted host filesystem access.
- No privileged container execution.
- Configurable CPU, memory and execution-time limits.
- Restricted network access.
- Controlled command execution.
- Workspace cleanup after execution.

The platform must not modify real production systems in the initial local implementation.

Validation and execution workspaces must remain separate from the platform's core application environment.

The validation workspace must not have unrestricted access to the execution workspace.

Network access must be disabled by default in isolated validation environments and enabled only when explicitly required and authorized.

Preserve required execution logs, validation evidence and rollback information before workspace cleanup.

Workspace cleanup must not delete audit records or evidence required for incident investigation.

### 12.5 Patch Application and Approval Enforcement

Before applying a patch, the Recovery Orchestrator must verify:

- Validation has passed for the exact patch version.
- The Risk Engine has permitted execution.
- The selected operating mode allows the action.
- Human approval is present when required.
- Approval is associated with the same patch version.
- The patch has not changed since validation and approval.

In Autonomous Mode, only policy-permitted patches may proceed without human approval.

In Human-Approved Mode, an authorized user must approve the exact validated patch version.

Any modification to a patch invalidates its previous validation and approval. The updated patch must pass validation and obtain fresh approval where required.

Recheck the current policy version and risk decision immediately before execution.

Verify that the validation result belongs to the exact patch version and source revision.

Verify that approval is valid, has not been revoked and belongs to the exact validated patch version.

Confirm that the operating mode has not changed since the execution decision was made.

Reject execution if any required validation, approval or policy evidence is missing, expired or inconsistent.

### 12.6 Execution, Verification and Rollback

Before applying a patch, the platform must create a recovery snapshot or equivalent backup of the controlled target workspace.

The execution workflow is:

1. Verify execution authorization.
2. Capture the target workspace state.
3. Apply the approved patch.
4. Run post-application health checks.
5. Execute recovery verification checks.
6. Mark the incident as recovered only when the required checks pass.
7. If recovery fails, initiate rollback using the captured recovery state.
8. Verify that rollback completed successfully.
9. Record the execution and rollback results.

If rollback fails, the incident must be marked as requiring manual intervention and further automatic execution must be blocked.

Assign a unique execution ID to every recovery execution.

Use idempotency controls to prevent duplicate patch application.

If execution times out or its outcome is uncertain, reconcile the actual target workspace state before retrying.

Record the source revision and patch version applied during execution.

Preserve rollback snapshots until recovery verification or rollback completion is confirmed.

Do not report successful recovery when verification is incomplete or its result is uncertain.

If rollback cannot be verified, block further automatic execution and require manual intervention.

### 12.7 Execution Security Controls

- Patch application must be performed by a controlled execution component.
- The AI provider must not have direct access to the execution environment.
- The AI provider must not receive execution credentials or approval tokens.
- Patch paths must be validated to prevent path traversal.
- Shell commands and scripts must not execute without explicit allowlist-based controls.
- Secrets and sensitive values must be excluded from AI prompts and logs.
- Execution must be subject to timeouts and resource limits.
- All execution, approval, validation and rollback actions must be auditable.
- A platform-level emergency stop must be available to authorized administrators.

Execute patches using a dedicated, restricted execution identity.

Prevent execution processes from accessing approval credentials, AI provider credentials or unrelated secrets.

Apply explicit allowlists for permitted commands, tools and target directories.

Prevent unauthorized changes to platform configuration and security-sensitive files.

Record the execution identity, target workspace, commands or operations performed, and final outcome.

Ensure emergency stop prevents new execution attempts and safely handles operations already in progress.

### 12.8 Patch Version and Audit Management

Each generated patch must have an immutable version identifier.

The platform must retain:

- Original patch content and version.
- Incident and investigation references.
- AI provider and model metadata.
- Validation results.
- Risk evaluation results.
- Approval or rejection details.
- Execution outcome.
- Recovery verification and rollback results.

A new patch version must be created whenever the proposed code changes. Previous versions and their associated decisions must remain available for audit.
Patch versions must be immutable once generated and stored.

Every new version must have a reference to its preceding version where applicable.

Validation, risk evaluation, approval and execution records must reference the exact patch version.

Previous patch versions and their associated evidence must remain available for audit.

Audit history must preserve failed, rejected, rolled-back and successful execution attempts.

No historical validation or approval record may be silently reassigned to a newer patch version.

### 12.9 Initial Implementation Scope

The initial implementation will demonstrate patch generation and recovery against a controlled local demo application.

The design will support isolated validation, independent testing, approval enforcement, controlled application and rollback.

Real production deployment and modification of external production systems are outside the initial implementation scope.

## 13. Service Communication and Data Ownership
Frontend communicates only with the Core API.

Core API communicates with the Recovery Orchestrator.

Recovery Orchestrator coordinates the internal modules and independently deployable services.

Each service accesses its own data through its persistence interface.

All services may use the same PostgreSQL instance initially, but must not directly access another service's tables.

### 13.1 Purpose

The platform uses clearly defined service boundaries to support independent deployment, maintainability, scalability and controlled communication.

Each service must interact with other services through documented APIs or approved messaging contracts. Services must not directly access another service's internal data or database tables.

### 13.2 Service Communication

The initial implementation will use REST APIs over the internal Docker network for synchronous service-to-service communication.

The following communication responsibilities apply:

| Source Component | Target Component | Purpose |
|---|---|---|
| Frontend | Core API | Submit incidents and view recovery status |
| Core API | Recovery Orchestrator | Initiate and retrieve recovery workflows |
| Recovery Orchestrator | Core API | Retrieve incident details and evidence through authenticated API |
| Recovery Orchestrator | AI Investigation Service | Send structured incident context and evidence for investigation |
| AI Investigation Service | Recovery Orchestrator | Return structured investigation findings and provider metadata |
| Recovery Orchestrator | Patch and Validation Service | Request patch generation and independent validation |
| Patch and Validation Service | Recovery Orchestrator | Return patch proposals, generation status and validation results |

**Internal Module Communication:**

The Policy Engine and Recovery Verification will initially operate as internal modules within the Recovery Orchestrator. Their interactions will use internal interfaces rather than separate network service calls.

The AI Patch Generation component will operate within the Patch and Validation Service.

All service requests must use documented request and response contracts.

The Recovery Orchestrator authenticates to Core API with a dedicated service identity and separately authenticates to AI Investigation with its dedicated service key. AI Investigation has no direct Core API client or database access. Each service authenticates and authorizes its own incoming service requests; no service reads another service's tables.

Requests should include:

- Unique request or correlation ID.
- Incident ID where applicable.
- Operation ID where applicable.
- Idempotency key for operations that may be retried.
- Authentication and authorization context.

Service communication failures must be handled through defined timeout, retry and error-handling policies.

### 13.3 Asynchronous Communication

The initial local implementation will primarily use synchronous REST communication.

The architecture will allow future asynchronous communication through a message broker for long-running operations such as investigation, patch generation, validation and recovery execution.

Future messaging integration may use AWS SQS and SNS or an equivalent messaging platform.

Asynchronous processing must support:

- Unique message identifiers.
- Correlation IDs.
- Retry handling.
- Duplicate message detection.
- Failed-message handling.
- Durable operation status tracking.

A message broker is not mandatory for the initial local implementation.

### 13.4 Data Ownership

The initial implementation will use one PostgreSQL database instance to simplify local deployment.

Logical data ownership will remain separated by service responsibility.

| Component | Data Ownership |
|---|---|
| Core API | Incident registration, incident metadata, and idempotency records for Core API operations |
| Recovery Orchestrator | Workflow state, execution decisions and recovery coordination |
| AI Investigation Service | Investigation results, AI provider metadata, InvestigationAttempt history and AI-owned investigation idempotency records |
| Patch and Validation Service | Patch versions, patch-generation metadata and validation results |
| Recovery Orchestrator – Policy Engine Module | Risk policies and policy evaluation records |
| Recovery Orchestrator – Recovery Verification Module | Recovery verification results |
| Audit Capability | Audit events and traceable activity records |

**IdempotencyRecord data ownership note:** IdempotencyRecord is owned by the Core API. It stores idempotency state for Core API operations (e.g. incident creation). RecoveryExecution, which is owned by the Recovery Orchestrator, holds its own idempotency key for recovery execution operations. These two mechanisms are independent and must not be conflated. No other service may directly access the idempotency_records table.

Each service must access its owned data through its repository or persistence interface.

No service may directly read or modify another service's internal tables.

### 13.5 Database and Transaction Management

- PostgreSQL will be the primary relational database for the initial implementation.
- Database schema ownership must follow service boundaries.
- Separate schemas or clearly controlled table ownership may be used within the shared database instance.
- Database migrations must be version-controlled.
- Cross-service workflows must not depend on a single distributed database transaction.
- Workflow consistency must be maintained through durable state transitions and controlled service operations.
- Idempotency records must prevent duplicate execution of critical operations.
- All timestamps must be stored in UTC.

### 13.6 Workflow and Audit Data

The Recovery Orchestrator must maintain the authoritative workflow state for each incident.

The platform must record:

- Incident lifecycle transitions.
- Investigation requests and results.
- Patch generation and version changes.
- Validation outcomes.
- Risk decisions.
- Approval and rejection actions.
- Patch application and rollback operations.
- Recovery verification results.
- Failures and retry attempts.

Audit records must be traceable to the relevant incident, operation, user or service identity, and timestamp.

Audit records must not be silently overwritten when a workflow is retried or a patch version changes.

**Additional Audit and Traceability Rules:**

- Every workflow event must include the relevant incident ID, operation ID and correlation ID where applicable.
- Audit records must preserve the original actor, service identity, action, outcome and timestamp.
- Retried operations and changed patch versions must create traceable events rather than silently replacing previous records.
- Audit history must remain protected against unauthorized modification or deletion.

### 13.7 Initial Implementation and Future Evolution

For the initial local implementation:

- PostgreSQL will run as a shared Docker Compose service.
- Service boundaries will be maintained through APIs and persistence interfaces.
- REST will be used for synchronous communication.
- No external message broker is required.
- The architecture will remain compatible with future asynchronous messaging and cloud deployment.

Future deployment may introduce independently managed databases, message brokers and cloud-managed persistence services where justified by scale and operational requirements.
## 14. Architecture Decisions, Assumptions and Design Approval

### 14.1 Key Architecture Decisions

| ADR-013 | Development Approach | Spec-Driven Development using Amazon Kiro | Ensures implementation is generated from reviewed requirements, architecture and approved specifications |
| ADR-014 | Risk and Execution Policy | Deterministic policy evaluation independent of AI | Prevents AI-generated recommendations from authorizing their own execution |
| ADR-015 | Testing Strategy | Automated unit, integration and contract testing with greater than 85% unit test line coverage | Establishes measurable quality gates for implementation and release readiness |

### 14.2 Assumptions

The architecture is based on the following assumptions:

- The initial implementation is a local demonstration environment.
- OpenAI API access will be available through secure configuration.
- A controlled demo application will be used as the recovery target.
- The platform will not directly modify real production systems.
- Human-Approved Mode will be the default execution mode.
- Autonomous Mode will be restricted by configured risk policies.
- All AI-generated patches will undergo independent validation.
- The initial implementation will use PostgreSQL and Docker Compose.
- Future cloud deployment may use AWS-compatible services.

**Additional Assumptions:**

- A valid OpenAI API credential will be available for real AI integration demonstrations.
- The Mock Provider will be used for deterministic automated testing without external AI credentials.
- AI patch generation and investigation will use the provider abstraction.
- The initial Autonomous Mode will permit only explicitly authorized low-risk patches after successful independent validation.
- The Policy Engine and Recovery Verification will initially operate as modules within the Recovery Orchestrator.
- The implementation will be generated through Kiro specifications derived from the approved requirements and architecture.

### 14.3 Explicit De-scopes

The following capabilities are outside the initial implementation scope:

- Direct recovery of real production applications.
- Automatic changes to external production infrastructure.
- Unrestricted shell or command execution.
- Unrestricted filesystem or network access.
- Production-grade enterprise identity provider integration.
- Mandatory cloud deployment.
- Mandatory message broker deployment.
- Fully autonomous execution of high-risk or critical changes.

These items may be considered for future versions after appropriate security, operational and architecture reviews.

### 14.4 Design Review and Approval Gate

Implementation code generation must not begin until the design has been reviewed.

The required sequence is:

1. Complete and review the Business Requirements Document.
2. Complete the architecture and design document.
3. Review service boundaries and responsibilities.
4. Review API contracts and data ownership.
5. Review authentication, authorization and security controls.
6. Review risk classification, resilience, idempotency and rollback.
7. Confirm testing strategy and quality gates.
8. Resolve material design gaps and record decisions.
9. Obtain architecture/design approval.
10. Create Kiro requirements and specifications from the approved design.
11. Review and approve Kiro specifications and implementation tasks.
12. Allow Kiro to generate implementation code from the approved specifications.

Any material change to approved requirements, architecture, APIs, data models or security controls must be documented and reviewed before the affected implementation is generated or changed.

### 14.5 Kiro Specification Alignment

The approved architecture must be translated into structured Kiro specifications.

The specifications must cover:

- Business and functional requirements.
- Non-functional requirements.
- Service boundaries and responsibilities.
- API contracts.
- Database entities and relationships.
- AI investigation and patch-generation workflows.
- Independent patch validation.
- Risk classification and execution policies.
- Authentication and authorization.
- Resilience, retries, timeouts and circuit breakers.
- Idempotency and rollback.
- Unit, integration, contract and security testing.
- Local deployment and configuration.

Kiro-generated implementation must follow the approved specifications.

The generated implementation must be verified against the approved design and assignment acceptance criteria before submission.

**Additional Kiro Specification Rules:**

- Each functional and non-functional requirement must have a unique identifier.
- Requirements must be traceable to their corresponding design components and implementation tasks.
- Acceptance criteria must be measurable and testable.
- Security, approval, risk and resilience requirements must be explicitly represented in the specifications.
- Generated implementation must be reviewed against the approved requirements and design before being considered complete.
- Any deviation from the approved design must be documented and reviewed.

### 14.6 Design Approval Record

The following details must be completed during the formal design review:

| Review Item | Details |
|---|---|
| Document | Architecture and Design Document |
| Version | 1.0 |
| Review Status | Pending Review |
| Reviewed By | To be assigned |
| Review Date | To be recorded |
| Approval Status | Pending Approval |
| Outstanding Actions | To be recorded |

Implementation code generation may begin only after the required design approval has been recorded.
