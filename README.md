# AI Autonomous Production Recovery Platform

A local-first reference platform for investigating production incidents, proposing repairs, and applying recovery changes under explicit human control. The SME 2026 demonstration uses deterministic mock providers and a SQLite database so the recovery scenario is repeatable without external AI credentials.

> **Implementation status:** The Human-Approved CLI recovery is the separately demonstrated end-to-end workflow. The dashboard supports incident investigation, patch generation and review, and validation/approval states, but dashboard patch execution is not implemented. Its approval path fails closed unless independent validation passes; that validator is not configured in the standard demo launcher. Automatic Recovery is proposed only.

## What it does

- Registers incidents with structured evidence and persists them through the Core API.
- Routes investigation through the Recovery Orchestrator to the AI Investigation service.
- Generates a deterministic patch proposal from the submitted source context using the mock provider.
- Requires explicit operator approval in the CLI before applying a patch to a disposable execution copy.
- Runs JavaScript syntax checks and React server-side-rendering (SSR) checks before and after CLI patch application.
- Produces unique JSON and self-contained HTML reports for each CLI run.
- Provides a dashboard for incident intake, investigation findings, patch diff review, validation status, and authenticated approval/rejection controls.

The dashboard and CLI workflows are distinct. A dashboard-to-CLI handoff can reuse an incident and investigation, but the CLI generates a separate patch proposal and its terminal approval is not an approval record for the dashboard patch.

## Architecture

```mermaid
flowchart LR
  Operator[Operator] --> UI[React Dashboard]
  Operator --> CLI[SME Demo CLI]
  UI --> Core[Core API]
  CLI --> Core
  Core --> DB[(SQLite demo database)]
  Core --> Orch[Recovery Orchestrator]
  Orch --> Invest[AI Investigation]
  Orch --> Patch[Patch and Validation Service]
  CLI --> Sample[Trusted sample React application]
  CLI --> Copies[Disposable validation and execution copies]
  Copies --> SSR[JavaScript syntax and React SSR checks]
  CLI --> Reports[Unique JSON and HTML reports]
```

| Component | Local port | Responsibility |
|---|---:|---|
| React/Vite dashboard | 5173 | Incident and recovery review UI; browser requests go through the Vite proxy to Core API. |
| Core API | 8000 | Operator authentication, incident persistence, and browser-facing workflow boundary. |
| Recovery Orchestrator | 8001 | Authenticated service-to-service workflow dispatch. |
| AI Investigation | 8002 | Investigation using the selected provider; the SME demo uses a supplied deterministic fixture. |
| Patch and Validation | 8003 | Patch proposal/review APIs and validation requests. Independent validation needs additional trusted-source and worker configuration. |

The services communicate using backend-held credentials. Do not expose service credentials in frontend code or use the local demo settings on an internet-facing deployment.

## Technology

- Python 3.11+, FastAPI, Pydantic, SQLAlchemy, Alembic, and pytest.
- React, TypeScript, Vite, Vitest, and Node.js/npm.
- SQLite for the local SME demonstration; PostgreSQL migration integration is optional test infrastructure.
- Deterministic mock investigation and patch-generation providers for the repeatable demo.

## Setup

On Windows, install Python 3.11+, Node.js/npm, and Git. From PowerShell at the repository root:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --upgrade pip
.\.venv\Scripts\python.exe -m pip install -e .\shared
.\.venv\Scripts\python.exe -m pip install -e .\services\core-api -e .\services\recovery-orchestrator -e .\services\ai-investigation -e .\services\patch-validation
npm.cmd ci --prefix frontend
Push-Location .\demo\sample-react-app
npm.cmd ci
Pop-Location
```

`.env.example` is a configuration template, not a production secret store. Replace its `REPLACE_WITH_...` values with unique local values before using Docker Compose. The Windows demo launchers select local SQLite/mock settings and local test credentials; they are for a local-only test environment. No production provider key is required for the mock SME demo.

## Run the dashboard

Start the combined test-environment launcher from the project root:

```powershell
.\demo\start_dashboard_testenv.cmd
```

Open <http://127.0.0.1:5173>. The launcher starts the four backend services and Vite using the local demo configuration. Register the labelled React Dashboard Blank Page sample incident and start its investigation. The UI can display the findings and generated patch diff and request validation. In the standard SME configuration, independent validation is unavailable, so the approval gate should remain blocked. Dashboard patch execution is not available.

## Run the Human-Approved CLI demo

For a fresh CLI scenario, start the four backend services (without Vite):

```powershell
.\demo\start_services_testenv.cmd
```

Then, from a separate project-root PowerShell window:

```powershell
.\.venv\Scripts\python.exe .\demo\run_sme_demo.py
```

Review the proposed unified diff. The runner waits for an explicit `approve` or `reject` decision in the terminal. On approval, it applies the patch only to a disposable execution copy and runs post-fix verification there. Rejection prevents application. The runner writes a uniquely named JSON report and matching offline HTML report under `demo/run-reports/`; it does not overwrite earlier reports.

To continue from an existing dashboard incident and investigation, use both IDs shown by the dashboard:

```powershell
.\.venv\Scripts\python.exe .\demo\run_sme_demo.py --incident-id <INCIDENT_ID> --investigation-id <INVESTIGATION_ID>
```

This reuses those records and validates that they match the supported sample revision. It creates a separate CLI patch proposal and still requires the CLI terminal approval. It does not execute the dashboard patch.

## Tests and evidence

```powershell
.\.venv\Scripts\python.exe -m pytest
npm.cmd test --prefix frontend
npm.cmd run build --prefix frontend
```

The repository's recorded verification summaries are in [demo/VERIFICATION_STATUS.md](demo/VERIFICATION_STATUS.md) and [demo/SME_2026_END_TO_END_READINESS.md](demo/SME_2026_END_TO_END_READINESS.md). They describe the date and scope of recorded runs; they are not a claim that tests were rerun for every checkout. The PostgreSQL migration test is skipped unless `TEST_DATABASE_URL` is configured. No coverage percentage is claimed because no current coverage report is included.

A historical successful CLI JSON report is available at [demo/run-reports/sme-demo-report-e58f0ba211d043888bf7e3d4bfaaeb35.json](demo/run-reports/sme-demo-report-e58f0ba211d043888bf7e3d4bfaaeb35.json). It records one successful run; it is not a live browser test or a claim that the dashboard executes patches. Its matching HTML report stays in the local workspace because it includes an absolute temporary path.

## Evidence boundaries and limitations

- Investigation and patch generation in the SME demo use deterministic mock providers. The investigation fixture is supplied sample evidence, not a live LLM result.
- CLI verification uses JavaScript syntax checks and React SSR checks, including the five sample render checks. SSR is not full browser automation.
- Dashboard approval is backend-authenticated and requires successful independent validation. The standard launcher lacks the trusted source snapshot and isolated validation-worker configuration, so this path fails closed.
- Dashboard patch execution is not implemented. The demonstrated patch application and post-fix SSR verification happen in the separate CLI workflow on a disposable execution copy.
- Automatic Recovery is proposed and is not implemented end to end.
- PostgreSQL migration integration requires a configured `TEST_DATABASE_URL`; it is not represented as a passing test when skipped.
- The local test launcher contains demo-only credentials and must not be used for a production deployment.

See [docs/architecture-design.md](docs/architecture-design.md), [docs/business-requirements.md](docs/business-requirements.md), and the [Kiro requirements](.kiro/specs/ai-production-recovery/requirements.md), [design](.kiro/specs/ai-production-recovery/design.md), and [tasks](.kiro/specs/ai-production-recovery/tasks.md) for additional detail.
