# AI-Powered Autonomous Production Recovery Platform
## SME 2026 – Project Demonstration

This document provides access to the project demonstration and explains the key workflows showcased in the recording.

## 🎬 Demo Video

[**▶ Watch the complete project demonstration (Google Drive)**](https://drive.google.com/file/d/11FrQP8J2XM8puFtW_Twc-r9s5D1UI4pi/view?usp=sharing)

The recording demonstrates the platform's incident investigation, patch proposal, human approval and recovery validation capabilities.

## 1. Project Overview

The AI-Powered Autonomous Production Recovery Platform demonstrates an approach to production incident recovery using AI-assisted investigation, automated patch generation, validation and explicit human approval.

The project focuses on reducing manual effort during incident diagnosis and recovery while retaining operator control over potentially impactful changes.

## 2. Dashboard Demonstration

The dashboard workflow demonstrates:

1. Creating and managing production incidents.
2. Listing incidents in newest-first order with serial numbering.
3. Triggering AI-assisted incident investigation.
4. Reviewing investigation findings and root-cause analysis.
5. Generating and inspecting a proposed patch.
6. Enforcing human approval and validation safeguards.

**Safety behaviour:** Dashboard patch validation remains fail-closed when the required trusted source configuration and independent validation worker are unavailable. The system does not bypass this restriction.

## 3. CLI-Based Recovery Demonstration

The CLI workflow demonstrates a separate recovery path using an existing incident and completed investigation.

The demonstration includes:

1. Selecting an existing incident and investigation.
2. Generating a distinct CLI patch proposal.
3. Reproducing the original defect in a disposable validation workspace.
4. Reviewing the proposed code diff.
5. Requesting explicit operator approval.
6. Applying the approved patch only to the disposable execution copy.
7. Running post-fix React server-side rendering (SSR) checks.
8. Generating JSON and HTML execution reports.

### Demonstrated Recovery Scenario

**Defect:** React dashboard renders a blank page when API data is null.

**Root cause:** Missing null and undefined guards in:
- `extractDashboardItems()`
- `isDashboardReady()`

**Proposed fix:** Add input validation and safe fallback return values to prevent runtime exceptions.

### Recorded CLI Verification Evidence

| Verification | Result |
|---|---:|
| Pre-fix checks | 2/5 passed |
| Pre-fix expected failures | 3 |
| Operator approval | Approved |
| Post-fix SSR checks | 5/5 passed |
| Syntax validation | Passed |
| Execution report | SUCCESS |

The patch was applied only to the disposable execution workspace.

## 4. Architecture and Safety Principles

The implementation demonstrates the following principles:

- Human-in-the-loop approval before patch execution.
- Separation of investigation, patch generation and validation responsibilities.
- Fail-closed behaviour when trusted validation prerequisites are unavailable.
- Disposable execution workspaces for the CLI recovery demonstration.
- Structured JSON and HTML execution evidence.

## 5. Technology Stack

- Python and FastAPI
- React and TypeScript
- Node.js
- REST APIs
- AI provider abstraction
- Automated testing and validation
- Git-based patch generation and application

## 6. Important Implementation Boundaries

The demonstration should be understood within these boundaries:

- AI providers use deterministic mock implementations; this is not a live LLM-powered production deployment.
- Dashboard and CLI are separate demonstration workflows, not one fully integrated end-to-end execution.
- React SSR checks are not browser-based end-to-end tests.
- Disposable local workspaces demonstrate isolation but are not a hardened container sandbox.
- Independent dashboard validation remains blocked unless its trusted-source and worker prerequisites are configured.

These limitations are explicitly documented to distinguish implemented capabilities from future production-hardening work.

## 7. Supporting Documentation

Refer to the project repository for:

- Technical Design and Implementation Report
- Technical Presentation
- Setup, Installation and Demo Usage Guide
- Test Evidence
- Source code and architecture documentation

## 8. Closing Note

This project demonstrates a safety-conscious approach to AI-assisted production recovery, combining automated investigation and patch proposals with explicit human approval and validation evidence.

**Project:** AI-Powered Autonomous Production Recovery Platform  
**Submission:** SME 2026 – AI in Action / Greenfield Development
