
# Requirements: AI Autonomous Production Recovery Platform

## 1. Introduction

The AI Autonomous Production Recovery Platform is a local-first demonstration system that detects application incidents, investigates probable root causes, generates AI-assisted code patches, validates proposed changes, and coordinates controlled recovery.

The system shall support two operating modes:
- **Human-Approved Mode:** An authorized operator must explicitly approve a validated patch before application.
- **Autonomous Mode:** Only explicitly policy-authorized low-risk patches may be applied automatically after independent validation.

Human-Approved Mode shall be the initial default.

The initial implementation shall run locally using Docker Compose. It shall not directly modify real production systems.

## 2. Glossary

- **Incident:** A detected application error or failure submitted for investigation.
- **Investigation:** Analysis of incident evidence to identify probable root causes.
- **Patch:** A proposed code change intended to correct an identified issue.
- **Patch Version:** An immutable version of a proposed patch.
- **Validation:** Independent checks performed against a proposed patch before execution.
- **Recovery:** Applying an eligible patch and verifying that the application has recovered.
- **Operating Mode:** The configured Human-Approved Mode or Autonomous Mode.
- **Risk Classification:** The assessment of a proposed change as low, medium, high, critical, or prohibited.
- **Source Revision:** The specific source-code revision against which a patch is generated and validated.

## 3. Functional Requirements

### Requirement 1: Incident Registration

**User Story:** As an operator, I want to submit an application incident so that the platform can investigate and manage its recovery.

#### Acceptance Criteria

1. WHEN an authorized client submits valid incident details, THE Core API SHALL create an incident with a unique incident ID.
2. WHEN an incident is created, THE platform SHALL record the available application details, error information, evidence references, timestamp, and initial workflow state.
3. WHEN an incident request is invalid, THE Core API SHALL return a structured error response.
4. WHEN an incident is created successfully, THE platform SHALL make its current status available through the API.
5. THE platform SHALL assign a correlation ID to support traceability across services.

### Requirement 2: AI-Based Incident Investigation

**User Story:** As an operator, I want the platform to investigate incident evidence using an AI provider so that probable root causes and corrective actions can be identified.

#### Acceptance Criteria

1. WHEN an incident is ready for investigation, THE Recovery Orchestrator SHALL send the relevant evidence to the AI Investigation Service.
2. WHEN the AI Investigation Service receives an investigation request, IT SHALL use the configured AI provider through the provider abstraction.
3. THE AI Investigation Service SHALL request structured findings containing probable root cause, supporting evidence, recommended corrective actions, relevant files, confidence assessment, potential risks, and missing information.
4. WHEN the AI provider returns a response, THE AI Investigation Service SHALL validate the response against the expected schema.
5. IF the response is malformed or incomplete, THEN THE service SHALL reject it and record the failure.
6. THE platform SHALL exclude or redact secrets, credentials, and unrelated personal information before sending evidence to an external AI provider.
7. THE platform SHALL record provider and model metadata for investigation traceability.

### Requirement 3: AI-Based Patch Generation

**User Story:** As an operator, I want the platform to generate a proposed code patch using AI so that corrective changes can be evaluated.

#### Acceptance Criteria

1. WHEN investigation findings are available, THE Recovery Orchestrator SHALL request patch generation from the Patch and Validation Service.
2. WHEN the service receives a valid request, THE AI Patch Generation component SHALL use the configured AI provider to generate a proposed code diff.
3. THE generated patch SHALL reference the incident, investigation, patch version, and source revision.
4. THE service SHALL validate the generated patch structure and permitted file references before accepting it.
5. IF the generated patch is malformed, references an invalid source revision, or attempts prohibited file changes, THEN THE service SHALL reject it.
6. THE service SHALL record patch-generation status and relevant provider and model metadata.
7. THE AI-generated patch SHALL remain a proposal and SHALL NOT directly approve or execute itself.

### Requirement 4: Independent Patch Validation

**User Story:** As an operator, I want every generated patch to be independently validated so that unsafe or incorrect changes cannot proceed to recovery.

#### Acceptance Criteria

1. WHEN a patch is generated, THE Patch and Validation Service SHALL validate it independently of the AI generation process.
2. THE validation process SHALL verify patch integrity, permitted file changes, and source revision consistency against the trusted source repository and immutable commit snapshot.
3. THE service SHALL execute applicable unit, integration, contract, and security checks in a disposable isolated workspace with restricted files, allowlisted commands, resource limits, and network disabled by default.
4. THE service SHALL generate a unique validation ID and record the exact patch ID, patch version, source revision, validation status, and evidence.
5. IF validation fails due to patch content (substantive failure), THEN THE patch SHALL NOT be eligible for execution and THE ValidationRun SHALL be recorded with `validation_status` = FAILED and `failure_category` = SUBSTANTIVE.
6. IF a patch is modified after validation, THEN THE previous validation result SHALL no longer authorize execution of the modified patch.
7. THE service SHALL return structured validation results to the Recovery Orchestrator.
8. WHEN an infrastructure transient occurs after a validation attempt starts (including workspace setup failure, test runner crash, or isolation environment failure), THE Patch and Validation Service SHALL record that attempt as ABANDONED with `failure_category` = INFRASTRUCTURE_TRANSIENT and return a safe retryable result. THE Recovery Orchestrator SHALL own the retry counter, backoff, and dispatch of a new validation ID for the same patch ID/version, subject to `MAX_VALIDATION_ATTEMPTS`. An attempt blocked before start because trusted source identity, source integrity, or isolation policy cannot be established SHALL return BLOCKED without a ValidationRun. Each superseded attempt SHALL be recorded as ABANDONED.
9. WHEN the validation infrastructure retry limit is exhausted, THE incident SHALL transition to FAILED with `failure_category` = VALIDATION_INFRASTRUCTURE_EXHAUSTED. THE patch SHALL NOT be classified as substantively failed. All abandoned ValidationRun records SHALL be preserved for audit.
10. Infrastructure transient failures SHALL NOT trigger the substantive validation failure path and SHALL NOT require patch regeneration.

### Requirement 5: Risk Classification and Policy Evaluation

**User Story:** As an administrator, I want proposed patches to be evaluated against risk policies so that recovery actions follow defined safety controls.

#### Acceptance Criteria

1. WHEN a patch passes independent validation, THE Recovery Orchestrator's Policy and Risk Engine SHALL evaluate the proposed change.
2. THE risk evaluation SHALL consider configured risk rules, affected files, change scope, validation evidence, and available context.
3. WHEN a patch is classified as low risk, THE policy engine SHALL determine whether it meets the conditions for autonomous execution.
4. WHEN a patch is classified as medium risk, THE platform SHALL require authorized human review in the initial implementation.
5. WHEN a patch is classified as high risk, critical, prohibited, or uncertain, THE platform SHALL block automatic execution and escalate it for review.
6. IF the policy engine is unavailable or cannot determine a safe decision, THEN THE platform SHALL fail closed and prevent execution.
7. THE platform SHALL record the risk classification, policy version, decision, and reason.

### Requirement 6: Operating Mode Management

**User Story:** As an authorized administrator, I want to configure the operating mode so that recovery execution follows the required level of control.

#### Acceptance Criteria

1. THE platform SHALL support Human-Approved Mode and Autonomous Mode.
2. THE initial default operating mode SHALL be Human-Approved Mode.
3. WHEN the operating mode is changed, THE platform SHALL verify that the requesting user has administrator authorization.
4. THE platform SHALL record every operating mode change in the audit trail.
5. WHEN Human-Approved Mode is active, THE platform SHALL require explicit approval from an authorized operator before patch application.
6. WHEN Autonomous Mode is active, THE platform SHALL permit automatic application only for low-risk patches explicitly allowed by policy after successful independent validation.
7. NEITHER operating mode SHALL bypass validation, security policies, workspace restrictions, or rollback safeguards.
8. THE platform SHALL refuse an operating mode change request when any incident is currently in the APPROVED state. THE platform SHALL return an error identifying the conflict and SHALL not change the mode until all incidents in APPROVED have transitioned to another state.

### Requirement 7: Human Approval and Rejection

**User Story:** As an authorized operator, I want to review and approve or reject a validated patch so that I retain control over recovery actions in Human-Approved Mode.

#### Acceptance Criteria

1. WHEN a patch passes validation and requires human approval, THE platform SHALL make the proposed patch, risk assessment, and validation evidence available for review.
2. WHEN an authorized operator approves a patch, THE platform SHALL record the approver identity, patch ID, exact patch version, validation ID, decision, and timestamp.
3. WHEN an authorized operator rejects a patch, THE platform SHALL record the rejection reason and prevent its application.
4. THE platform SHALL verify that approval applies to the exact patch version and source revision being executed.
5. IF the patch changes after approval, THEN THE previous approval SHALL no longer authorize execution.
6. THE platform SHALL prevent unauthorized users from approving or rejecting patches.

### Requirement 8: Controlled Patch Execution

**User Story:** As an operator, I want approved or policy-authorized patches to be applied in a controlled workspace so that recovery can be performed safely.

#### Acceptance Criteria

1. WHEN a patch is eligible for execution, THE Recovery Orchestrator SHALL verify the current operating mode, risk decision, validation result, and applicable approval.
2. THE platform SHALL apply the exact validated patch version to the controlled target workspace.
3. THE execution process SHALL use restricted permissions and permitted file and command scopes.
4. THE platform SHALL prevent unrestricted filesystem, shell, or network access.
5. THE platform SHALL record the execution ID, incident ID, patch ID, patch version, source revision, and execution result.
6. THE platform SHALL support idempotent execution requests and prevent duplicate execution caused by retries.
7. THE initial implementation SHALL operate only on a controlled local demonstration target and SHALL NOT modify real production systems.

### Requirement 9: Recovery Verification and Rollback

**User Story:** As an operator, I want the platform to verify recovery and roll back unsuccessful changes so that failed recovery attempts do not remain silently applied.

#### Acceptance Criteria

1. WHEN patch application completes, THE Recovery Verification module SHALL check whether the target application has recovered.
2. WHEN verification succeeds, THE platform SHALL record the recovery result and mark the incident as recovered.
3. WHEN verification fails, THE platform SHALL initiate the configured rollback or retry process.
4. THE rollback operation SHALL be associated with the exact execution and patch version.
5. THE platform SHALL record rollback actions, results, and supporting evidence.
6. IF rollback cannot be verified, THEN THE platform SHALL mark the outcome as requiring manual intervention.
7. THE platform SHALL NOT mark an incident as recovered when the execution or verification outcome remains uncertain.

### Requirement 10: Incident Lifecycle and Reporting

**User Story:** As an operator, I want to track incident progress and review a complete recovery report so that I can understand every action taken.

#### Acceptance Criteria

1. THE Recovery Orchestrator SHALL maintain explicit incident workflow states.
2. THE platform SHALL support the states DETECTED, CREATED, INVESTIGATING, INVESTIGATION_COMPLETED, PATCH_PREPARING, PATCH_READY, VALIDATING, VALIDATION_PASSED, VALIDATION_FAILED, AWAITING_APPROVAL, APPROVED, REJECTED, POLICY_BLOCKED, APPLYING, VERIFYING, RECOVERED, ROLLBACK_IN_PROGRESS, ROLLED_BACK, FAILED, and REPORTED.
3. THE platform SHALL reject invalid state transitions and record the reason.
4. WHEN a recovery workflow completes or fails, THE platform SHALL generate an incident report.
5. THE report SHALL include investigation findings, patch details, validation evidence, risk decisions, approval details where applicable, execution results, and recovery or rollback outcomes. WHERE a validation-related terminal failure occurred, THE report SHALL include `failure_category` with value SUBSTANTIVE or VALIDATION_INFRASTRUCTURE_EXHAUSTED as applicable. `failure_category` SHALL be null for successful recovery, authorized operator closures, and FAILED states reached by non-validation paths (investigation exhaustion, patch-generation exhaustion, rollback failure, recovery limit exhaustion); for those paths the terminal state transition and linked audit records preserve the specific failure reason.
6. THE platform SHALL make incident status and report details available through authorized API operations.

### Requirement 11: Audit and Traceability

**User Story:** As an administrator or reviewer, I want all important platform actions to be auditable so that decisions and recovery activities can be traced.

#### Acceptance Criteria

1. THE platform SHALL record incident lifecycle transitions, investigation requests and results, patch generation, patch versions, validation outcomes, risk decisions, approvals, rejections, execution, rollback, and recovery verification.
2. EACH audit record SHALL include the relevant incident, operation, user or service identity, and timestamp.
3. WHERE APPLICABLE, audit records SHALL include patch version, source revision, validation ID, policy version, and decision reason.
4. THE platform SHALL preserve audit history when workflows are retried or patch versions change.
5. THE platform SHALL prevent audit records from being silently overwritten.

## 4. Non-Functional Requirements

### Requirement 12: Authentication and Authorization

**User Story:** As an administrator, I want access to protected operations to be controlled by roles and permissions so that only authorized users can perform sensitive actions.

#### Acceptance Criteria

1. THE backend SHALL enforce authentication and authorization for protected operations.
2. THE platform SHALL distinguish administrator, approver, and operator permissions.
3. ONLY an authorized administrator SHALL be permitted to change the operating mode.
4. ONLY an authorized approver SHALL be permitted to approve or reject a patch.
5. THE platform SHALL NOT rely on frontend controls alone to enforce permissions.
6. THE platform SHALL protect AI credentials and other secrets from exposure in frontend code, logs, or API responses.
7. THE platform SHALL use secure configuration for local credentials and service settings.

### Requirement 13: Resilience and Reliability

**User Story:** As an operator, I want the platform to handle service failures safely so that transient errors do not cause uncontrolled recovery actions.

#### Acceptance Criteria

1. THE platform SHALL configure appropriate timeouts and bounded retries for external AI provider calls and service communication.
2. THE platform SHALL implement circuit-breaker protection for applicable external provider calls.
3. WHEN an execution request has an uncertain timeout outcome, THE platform SHALL reconcile the execution state before attempting another execution.
4. THE platform SHALL use idempotency controls to prevent duplicate operations.
5. THE platform SHALL reject reuse of an idempotency key with a different request payload.
6. THE platform SHALL preserve workflow and execution evidence needed for recovery and reconciliation.
7. THE platform SHALL expose health and readiness information for its services.
8. THE platform SHALL maintain five durable per-incident retry counters: `investigation_attempt_count`, `patch_gen_attempt_count`, `validation_attempt_count`, `rework_attempt_count`, and `recovery_attempt_count`. Each counter's maximum value SHALL be environment-configurable.
9. EACH counter SHALL be incremented atomically with the state transition it governs, including the initial attempt. The retry transition SHALL fire when `current_count < MAX_*`. The exhaustion transition SHALL fire when `current_count == MAX_*`. Total attempts SHALL never exceed the configured maximum.
10. THE `investigation_attempt_count` and `patch_gen_attempt_count` counters SHALL be independent. `patch_gen_attempt_count` SHALL reset to 0 when a new patch version is initiated. `validation_attempt_count` SHALL reset to 0 when a new validation cycle is initiated. `rework_attempt_count` SHALL be shared across all rework entry points and SHALL NOT be incremented by post-rollback retry (T-33). `recovery_attempt_count` SHALL be governed exclusively by T-33 and SHALL not affect rework budgets.

### Requirement 14: AI Provider Abstraction and Safety

**User Story:** As a developer, I want AI providers to be replaceable through a common interface so that the platform can support different providers without changing core business logic.

#### Acceptance Criteria

1. THE platform SHALL use a provider abstraction for AI investigation and patch generation.
2. THE initial genuine AI provider SHALL be OpenAI through secure environment-based configuration.
3. THE platform SHALL provide a deterministic mock provider for automated tests.
4. THE provider abstraction SHALL allow future integration with Amazon Bedrock without requiring changes to core business logic.
5. THE platform SHALL validate AI responses before using them in downstream workflows.
6. THE platform SHALL treat incident evidence and AI-generated patches as untrusted input.
7. THE AI provider SHALL NOT approve patches, bypass policy checks, or directly execute recovery actions.

### Requirement 15: Testing and Quality Gates

**User Story:** As a reviewer, I want measurable test evidence so that I can verify the correctness and safety of the platform.

#### Acceptance Criteria

1. THE platform SHALL include unit tests for business logic, workflow states, AI provider handling, patch generation, validation, risk decisions, authorization, resilience, idempotency, rollback, and reporting.
2. THE implementation SHALL achieve greater than 85% unit test line coverage.
3. THE platform SHALL include integration tests for interactions between the major services.
4. THE platform SHALL include API contract tests for agreed service interfaces.
5. THE platform SHALL include security tests for authentication, authorization, secret handling, workspace isolation, and approval controls.
6. THE platform SHALL include end-to-end tests covering Human-Approved Mode and Autonomous Mode.
7. THE project SHALL generate and retain test execution and coverage reports as evidence.

### Requirement 16: Local Deployment and Cloud Readiness

**User Story:** As a developer, I want to run the platform locally with repeatable configuration so that the solution can be demonstrated without mandatory cloud infrastructure.

#### Acceptance Criteria

1. THE initial implementation SHALL use React with Vite and TypeScript for the frontend.
2. THE backend services SHALL use Python and FastAPI.
3. THE initial deployment SHALL use Docker Compose.
4. THE platform SHALL use PostgreSQL for persistent data storage.
5. THE platform SHALL use REST APIs for initial synchronous service communication.
6. THE platform SHALL support environment-based configuration for credentials, provider selection, and service settings.
7. THE initial local implementation SHALL NOT require AWS credentials or AWS infrastructure.
8. THE architecture SHALL support future AWS-compatible integrations through replaceable adapters without embedding AWS-specific dependencies in core business logic.

### Requirement 17: Maintainability and Service Boundaries

**User Story:** As a developer, I want clear service responsibilities and data ownership so that the platform remains maintainable and can evolve independently.

#### Acceptance Criteria

1. THE platform SHALL maintain the approved boundaries between the Frontend, Core API, Recovery Orchestrator, AI Investigation Service, and Patch and Validation Service.
2. THE AI Patch Generation component SHALL remain a logical component within the Patch and Validation Service in the initial implementation.
3. THE Policy and Risk Engine and Recovery Verification SHALL remain modules within the Recovery Orchestrator in the initial implementation.
4. THE services SHALL communicate through defined interfaces and contracts.
5. THE platform SHALL enforce logical data ownership and prevent services from directly accessing another service's tables.
6. THE implementation SHALL keep provider integrations and infrastructure-specific concerns behind replaceable interfaces.

## 5. Constraints and Explicit De-scopes

The initial implementation is limited to a controlled local demonstration.

The following are outside the initial implementation scope:

- Direct recovery of real production applications.
- Automatic changes to external production infrastructure.
- Unrestricted shell, filesystem, or network access.
- Production-grade enterprise identity provider integration.
- Mandatory AWS or other cloud deployment.
- Mandatory external message broker deployment.
- Fully autonomous execution of high-risk or critical changes.

## 6. Assumptions

- OpenAI API access will be available through secure configuration for genuine AI integration.
- A mock AI provider will be used for deterministic automated tests.
- A controlled demonstration application will be used as the recovery target.
- Human-Approved Mode is the default operating mode.
- Autonomous Mode is restricted by configured risk policies.
- All generated patches require independent validation.
- PostgreSQL and Docker Compose will be used for the initial local implementation.
- Future cloud deployment may use AWS-compatible services.

## 7. Requirement Traceability

The requirements in this document are derived from the approved Business Requirements Document and Architecture Design Document.

The implementation shall be generated through Kiro Spec-Driven Development and reviewed against these requirements and their acceptance criteria.

Any material deviation from the approved requirements or architecture shall be documented and reviewed before the affected implementation is generated or changed.
