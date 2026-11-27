# Business Requirements Document
## AI Autonomous Production Recovery Platform

**Version:** 0.1 – Draft  
**Development approach:** Greenfield  
**Methodology:** Spec-Driven Development  
**Initial AI provider:** OpenAI API  
**Architecture strategy:** Provider-independent, hybrid multi-service architecture  
**Deployment for assignment:** Local demonstration environment

---

## 1. Business Context

Modern web applications can experience incidents such as blank pages, rendering failures, JavaScript exceptions and failed API requests.

Identifying the root cause, investigating the issue, preparing a corrective fix, validating the fix and restoring application functionality can involve multiple manual activities.

These activities may increase incident resolution time, operational effort and application downtime.

The proposed platform aims to streamline this recovery workflow through AI-assisted investigation, automated validation and controlled recovery.

## 2. Problem Statement

There is a need for a centralized platform that can detect application incidents, assist technical teams in identifying root causes, generate potential corrective patches, validate proposed changes safely and support controlled recovery.

The platform must maintain human oversight before any patch is applied and provide an auditable record of the recovery process.

## 3. Proposed Solution

Develop an AI-assisted production recovery platform that provides the following capabilities:

1. Detect frontend application errors and create incident records.
2. Collect relevant incident information and technical evidence.
3. Use an AI provider to investigate potential root causes.
4. Generate proposed corrective code patches using AI.
5. Validate AI-generated patches independently in an isolated workspace.
6. Evaluate patch risk using a configurable Recovery Policy and Risk Engine.
7. Apply patches according to the selected operating mode:
   - **Human-Approved Mode:** Require explicit approval from an authorized user before applying a patch.
   - **Autonomous Mode:** Allow eligible low-risk patches to be applied automatically after successful independent validation and policy checks.
8. Block high-risk, critical, prohibited or uncertain changes from automatic execution.
9. Apply permitted patches only within the controlled demonstration environment.
10. Verify whether the application has recovered.
11. Roll back unsuccessful changes when required.
12. Generate incident reports and maintain a complete audit trail.

## 4. Business Objectives

- Reduce manual effort involved in initial incident investigation.
- Accelerate identification of potential root causes.
- Assist developers in preparing corrective fixes.
- Prevent unvalidated or unapproved changes from being applied.
- Improve visibility into incident status and recovery progress.
- Maintain evidence and audit history for each recovery attempt.
- Establish a reusable architecture that can support different AI providers.

## 5. Stakeholders and Users

| Stakeholder | Responsibility |
|---|---|
| Application Support Team | Monitors incidents and recovery progress |
| Developers | Review investigation findings and proposed patches |
| Technical Operators | Coordinate validation and approval |
| Approver | Authorizes or rejects proposed changes |
| Engineering Management | Reviews recovery reports and platform effectiveness |

## 6. Functional Scope

### 6.1 Incident Management
- Capture frontend errors.
- Create and maintain incident records.
- Track incident lifecycle and status.
- Prevent duplicate incident creation where appropriate.

### 6.2 AI-Assisted Investigation
- Collect relevant evidence.
- Send investigation context to the configured AI provider.
- Generate root-cause hypotheses and recommendations.
- Preserve provider information and investigation results.

### 6.3 Patch Generation
- Generate corrective patch suggestions.
- Identify affected files and potential risks.
- Keep proposed changes separate from the application until approval.
### 6.4 Validation and Approval

- All AI-generated patches must undergo independent validation in an isolated workspace before execution.
- Validation should include relevant unit, integration, contract and security tests.
- Validation results and supporting evidence must be recorded.
- **Human-Approved Mode:** An authorized user must explicitly approve a validated patch before it is applied.
- **Autonomous Mode:** Only eligible low-risk patches may be applied automatically after successful independent validation and Recovery Policy checks.
- High-risk, critical, prohibited or uncertain patches must not be automatically applied and must be blocked or escalated for review.
- Any change to a patch after validation requires fresh validation. In Human-Approved Mode, the changed patch also requires fresh approval.

### 6.5 Recovery Verification
- Apply approved patches within the controlled environment.
- Run post-application verification.
- Record successful and unsuccessful recovery attempts.

### 6.6 Reporting and Monitoring
- Display incident lifecycle progress.
- Maintain an audit trail.
- Generate recovery reports containing investigation, patch, validation, approval and verification evidence.

## 7. AI Architecture Requirements

The solution must not be tightly coupled to a single AI provider.

The architecture must include:

- A common AI Provider Interface.
- A provider factory and configuration mechanism.
- An OpenAI API integration as the initial real AI provider.
- A mock provider for deterministic testing.
- A design that allows future integration with Amazon Bedrock or other compatible providers.

AI-generated recommendations and patches must be validated. AI output must not directly bypass the approval workflow.
## 7.1 Operating Modes

The platform shall support two configurable operating modes.

### Autonomous Mode
- The platform automatically investigates detected incidents.
- AI generates corrective patch suggestions.
- Proposed patches undergo automated testing and security validation.
- The Recovery Policy and Risk Engine evaluates patch risk.
- Patches meeting all configured low-risk policies may be automatically applied within the controlled environment.
- High-risk, uncertain or policy-violating changes are blocked and escalated.
- Failed recovery triggers rollback and controlled retry.
- All actions and decisions are recorded.

### Human-Approved Mode
- The platform automatically investigates incidents and generates patches.
- Automated validation is performed before approval.
- An authorized operator reviews the patch and validation evidence.
- Explicit approval is required before patch application.
- Rejected patches return to investigation with the rejection reason recorded.

### Mode Configuration
- Operating mode shall be configurable through backend configuration.
- The initial default mode shall be Human-Approved.
- Mode changes shall be restricted to authorized operators and recorded in the audit trail.
- Neither mode may bypass patch validation, security policies, workspace restrictions or rollback safeguards.
## 7.2 Deployment and Cloud Compatibility Strategy

The initial implementation shall run entirely in a local development environment without requiring AWS infrastructure.

The solution shall follow a cloud-ready and technology-independent design approach.

### Local Implementation
- React and Vite for the frontend.
- Python and FastAPI for backend services.
- Docker Compose for local service orchestration.
- PostgreSQL for persistent data storage.
- REST APIs for service communication.
- OpenAI API for the initial genuine AI integration.
- Local workspace for isolated patch testing and recovery.
- Environment-based configuration for application settings and credentials.

### Future AWS Compatibility
The architecture shall allow future integration with AWS services, including:

| Capability | Potential AWS service |
|---|---|
| Frontend hosting | Amazon S3 and CloudFront |
| Backend hosting | Amazon ECS |
| Relational database | Amazon RDS |
| Object storage | Amazon S3 |
| Event messaging | Amazon SQS and SNS |
| Secrets management | AWS Secrets Manager |
| Monitoring and logging | Amazon CloudWatch |
| Alternative AI provider | Amazon Bedrock |

### Design Constraints
- AWS-specific dependencies must not be embedded in core business logic.
- Cloud integrations must be implemented through replaceable adapters.
- Local execution must not require AWS credentials.
- The system must support configuration-based environment changes.
- Cloud deployment is outside the initial assignment implementation scope.

## 8. Non-Functional Requirements

### Security
- Protect backend AI credentials.
- Never expose AI API keys in frontend code.
- Enforce authentication and authorization.
- Maintain human approval controls.
- Validate and sanitize external inputs.
- Keep patch operations within the isolated workspace.

### Reliability
- Implement timeouts and controlled retries.
- Handle provider failures gracefully.
- Support idempotent incident operations.
- Maintain audit records for important state transitions.

### Maintainability
- Use clear service boundaries.
- Keep business logic separate from provider-specific integrations.
- Maintain documented API contracts.
- Support independently deployable services where appropriate.

### Testability
- Include unit, integration, API contract and end-to-end tests.
- Achieve greater than 85% unit test coverage.
- Validate important failure and recovery scenarios.

## 9. Assumptions

AI-generated patches are proposals and must undergo independent validation. Human approval is required in Human-Approved Mode, while Autonomous Mode may apply only explicitly permitted low-risk patches after successful validation and policy checks.

1. The initial implementation is intended for a controlled local demonstration.
2. No connection to a real production environment is required for the assignment.
3. A developer or operator initiates and supervises recovery activities.
4. OpenAI API access and credentials will be available for genuine AI integration.
5. AI-generated patches are suggestions and require validation and human approval.
6. The initial application scenarios will use controlled demonstration incidents.
7. The architecture should support future AI provider integrations.

## 10. Explicit Exclusions

The initial assignment implementation will not:

- Automatically modify a real production application.
- Deploy patches to live infrastructure.
- Bypass approval or policy controls required for the selected operating mode.
- Guarantee that AI-generated root-cause hypotheses are correct.
- Claim successful recovery without verification evidence.
- Depend exclusively on a single AI provider.
- Include unrestricted autonomous production access.

## 11. Success Criteria

The solution will be evaluated against the following outcomes:

| Area | Success criterion |
|---|---|
| Incident management | Incidents can be created and tracked |
| AI investigation | A genuine AI provider produces investigation results |
| Patch generation | AI can propose a corrective patch |
| Validation | Patches are tested in an isolated workspace |
| Human oversight | **Mode-Appropriate Execution Control:** Human approval is required in Human-Approved Mode. Autonomous Mode permits only policy-authorized low-risk patches after successful independent validation. High-risk and critical patches must be blocked from automatic execution. |
| Recovery | Post-application verification is recorded |
| Reporting | A complete incident recovery report is generated |
| Architecture | Service boundaries and provider independence are documented |
| Testing | Unit coverage exceeds 85%; integration and contract tests are demonstrated |
| Spec-Driven Development | Implementation is generated from reviewed and approved specifications |

## 12. Open Decisions

The following details will be finalized during architecture and design:

- Exact independently deployable service boundaries.
- Database technology and persistence strategy.
- OpenAI model selection.
- API contracts and integration protocols.
- Retry, timeout and circuit-breaker policies.
- Idempotency strategy.
- Deployment and configuration approach.

---

**Document status:** Initial business requirements draft.  
**Next milestone:** Requirements review and approval before architecture design.
### Resolved Decisions

1. **Service Boundaries:** A hybrid architecture with independently deployable services and selected internal modules has been chosen.
2. **Database:** PostgreSQL has been selected for the initial local implementation.
3. **AI Provider:** OpenAI is the planned real AI provider, with a mock provider for deterministic testing and Amazon Bedrock as a future option.
4. **Communication Protocol:** REST APIs will be used for service communication.
5. **Patch Generation:** AI will generate the proposed code diff, which will then undergo independent validation.
6. **Operating Modes:** Human-Approved Mode and Autonomous Mode will be supported, with mode-specific execution controls.

These decisions are documented in the Architecture Design Document. They are subject to final design approval.