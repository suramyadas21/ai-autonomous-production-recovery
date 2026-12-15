# SME 2026 Final Demonstration

## AI Autonomous Production Recovery Platform

**A local-first recovery workflow that turns an incident into a reviewed, validated, and traceable code change.**

> **Capability boundary:** Human-Approved Recovery is implemented and has a successful recorded run. Automatic Recovery is a proposed, policy-based capability; it has not been implemented end to end and is not demonstrated here.

---

## Slide 1 — The problem and the value

Production incidents need more than a plausible fix. Teams need to understand the failure, inspect the proposed change, verify it, control when it is applied, and retain evidence of the result.

The platform brings those steps into one recovery workflow:

- **Traceability:** incident, investigation, patch, approval, execution, and verification are linked.
- **Safety:** the demonstrated workflow requires an explicit terminal approval and applies only to a disposable execution copy.
- **Evidence:** the generated report records per-check outcomes, syntax checks, patch application, and the process result.
- **Extensibility:** the architecture and specifications describe a future policy-authorized automatic mode. That mode is clearly marked as proposed below.

## Slide 2 — Two modes, different implementation status

| Mode | Status | Execution rule |
|---|---|---|
| **Automatic Recovery** | **Proposed — not implemented end to end** | Execution would require explicit LOW-risk eligibility, all required validations passing, and an active policy decision authorizing the exact patch. Any missing or uncertain result must block execution. |
| **Human-Approved Recovery** | **Implemented and successfully demonstrated** | The operator reviews the actual diff and pre-fix results, explicitly approves in the terminal, then the runner applies the patch only to a disposable execution copy and runs post-fix checks. |

The demonstrated patch was classified LOW risk, but it still required and received explicit operator approval. That run is not evidence of automatic execution.

## Slide 3 — Verified Human-Approved architecture

```mermaid
flowchart LR
    OP[Operator at demo runner]
    RUN[SME demo runner]
    CORE[Core API]
    ORCH[Recovery Orchestrator]
    AI[AI Investigation<br/>deterministic mock]
    PATCH[Patch Validation<br/>deterministic mock generation]
    BASE[Baseline and validation copies<br/>temporary workspace]
    GATE{Explicit terminal<br/>approve / reject}
    EXEC[Disposable execution copy]
    SSR[Node.js syntax + React SSR checks]
    REPORT[Unique JSON + HTML reports]

    OP --> RUN
    RUN -->|Register incident| CORE
    CORE -->|Dispatch investigation| ORCH
    ORCH --> AI
    RUN -->|Poll findings| AI
    RUN -->|Source context + patch request| ORCH
    ORCH --> PATCH
    RUN -->|Poll proposed diff| PATCH
    RUN --> BASE
    BASE -->|Patch applicability check + pre-fix SSR| RUN
    RUN --> GATE
    GATE -->|Approve only| EXEC
    GATE -->|Reject: no application| REPORT
    EXEC --> SSR
    SSR --> REPORT

    classDef verified fill:#e8f5e9,stroke:#2e7d32,color:#183b1d;
    class RUN,CORE,ORCH,AI,PATCH,BASE,GATE,EXEC,SSR,REPORT verified;
```

The orchestration and service APIs are real in this run. Investigation and patch generation use deterministic mock providers. The runner executes the five React checks with Node.js server-side rendering (`renderToString`); this is not full browser automation. The supplied browser console error is sample evidence, not a browser capture from this run.

## Slide 4 — Automatic Recovery (proposed)

```mermaid
flowchart LR
    INC[Incident] --> INV[Investigation]
    INV --> GEN[Patch generation]
    GEN --> RISK{Explicit risk<br/>classification?}
    RISK -->|Not LOW, missing,<br/>or uncertain| BLOCK[Block automatic execution]
    RISK -->|LOW| VALID{Applicability and all<br/>required validations pass?}
    VALID -->|No / timeout / unknown| BLOCK
    VALID -->|Yes| POLICY{Active policy explicitly<br/>permits this patch?}
    POLICY -->|No / unavailable| BLOCK
    POLICY -->|Yes| COPY[Apply in disposable<br/>execution workspace]
    COPY --> VERIFY[Post-fix verification]
    VERIFY --> RESULT[Persist final result and report]
    BLOCK --> RESULT

    classDef proposed fill:#fff8e1,stroke:#ef6c00,color:#593800;
    class INC,INV,GEN,RISK,VALID,POLICY,BLOCK,COPY,VERIFY,RESULT proposed;
```

**This is a target flow, not a demonstrated feature.** The current backend does not provide the complete policy evaluator, durable automatic execution workflow, or dashboard status/approval APIs needed to make this mode operational. A future implementation must fail closed: `requires_human_review` is an investigation finding, not authorization, and a missing risk value must never become LOW by default.

## Slide 5 — Human-Approved run: recorded evidence

The successful run used for this presentation is:

- **Report status:** `SUCCESS`; process exit code `0`
- **Incident:** `6f25052f-c2f4-4e91-9853-88be0cfd409f`
- **Investigation:** `e8a9939e-5934-4b1c-99cf-4a04d7fdcf74`
- **Patch:** `9a8bcf71-014b-499b-bf5f-ac883fc0abea`
- **Investigation:** deterministic mock using the supplied findings fixture
- **Patch:** deterministic mock generated a unified diff from submitted source context
- **Approval:** explicit terminal decision recorded as `APPROVED`
- **Application:** successful, to the per-run disposable execution copy

### Before and after

| Check stage | Passed | Failed | Syntax |
|---|---:|---:|---|
| Pre-fix reproduction | 2/5 | 3/5 | PASS |
| Post-fix verification | 5/5 | 0/5 | PASS |

The three pre-fix failures reproduced null-data crashes in `extractDashboardItems`, `isDashboardReady`, and the Dashboard loading-state SSR check. After the approved patch, all five checks passed, including valid-data rendering and summary statistics.

The applied change adds safe defaults for unavailable dashboard data: item extraction returns an empty array, and readiness returns `false`. The report contains the exact generated diff and individual SSR results.

## Slide 6 — Reports and evidence boundaries

The run created a unique JSON report and its matching self-contained HTML report. Both are preserved in `demo/run-reports/`:

- [Successful JSON report](../demo/run-reports/sme-demo-report-9c1a665e5c154d36921ba94e08b1b6c4.json)
- [Successful HTML presentation report](../demo/run-reports/sme-demo-report-9c1a665e5c154d36921ba94e08b1b6c4.html)

The execution copy lived under a per-run temporary directory. The runner attempts cleanup at exit; the report’s path is provenance, not a retained workspace.

**What this run proves:** service-backed incident/investigation/patch flow, deterministic mock behavior, explicit terminal approval, disposable-copy application, syntax success, five passing SSR checks, and a successful report/process result.

**What it does not prove:** live LLM investigation or patch generation, automatic recovery, full browser automation, or production deployment.

---

# Five-minute demonstration script

| Time | Presenter action and talk track |
|---|---|
| **0:00–0:35** | “This project demonstrates a controlled path from incident evidence to a verified code change. I’ll show the implemented Human-Approved mode. Automatic Recovery is on the roadmap as a policy-based capability and is not enabled in this demo.” |
| **0:35–1:05** | Show the implemented architecture diagram. “The runner uses the real local service APIs. The investigation and patch providers are deterministic mocks, so the run is repeatable and does not depend on a live AI service.” |
| **1:05–1:40** | Register the incident and point out its ID and correlation details. “The incident describes a React dashboard that crashes when API data is null. The browser console error file is supplied scenario evidence.” |
| **1:40–2:15** | Show the investigation finding. “The mock investigation identifies missing null/undefined guards in the data utilities. This is fixture-backed deterministic output, not a live LLM response.” |
| **2:15–2:55** | Display the actual unified diff. “The deterministic patch generator uses the submitted source context. It adds safe defaults while retaining behavior for valid item arrays.” |
| **2:55–3:25** | Show pre-fix results: 3 failed, 2 passed; syntax passed. “The three failures reproduce the defect. The proposed patch is checked for applicability before the approval gate.” |
| **3:25–3:45** | Pause at the terminal prompt and explicitly enter `approve`. “Execution is gated by a human decision. A recommendation or LOW risk label does not substitute for this approval.” |
| **3:45–4:25** | Show patch application and post-fix results. “The patch was applied only to a disposable execution copy. All five SSR checks passed and JavaScript syntax passed.” |
| **4:25–5:00** | Open the HTML report and point to the approval, exact diff, check-by-check results, JSON link, and final status. “This is actual Node.js SSR verification, not browser automation. The JSON and HTML artifacts are unique and preserved.” |

## Presenter run commands

From the project root in PowerShell:

```powershell
demo\start_services.cmd
.venv\Scripts\python.exe demo\run_sme_demo.py
```

Review the displayed diff and enter `approve` only when ready to demonstrate the approved path. Use the report paths printed by the runner to open the new run’s JSON and HTML artifacts. Do not reuse or overwrite the historical report links above.

## Final submission checklist

- [ ] State clearly that Automatic Recovery is proposed and not implemented end to end.
- [ ] State clearly that investigation and patch generation use deterministic mock providers.
- [ ] Start the four services with `demo\start_services.cmd` and confirm health before presenting.
- [ ] Use the existing successful report pair for slides or backup evidence; do not overwrite it.
- [ ] For a live run, review the generated diff before entering the explicit terminal approval.
- [ ] Show the pre-fix 3-failure/2-pass reproduction and post-fix 5/5 result.
- [ ] Describe validation accurately as Node.js React SSR, not full browser automation.
- [ ] Explain that patch application occurs only in a temporary disposable execution copy.
- [ ] Show both the JSON and matching HTML report paths.
- [ ] Make no claim of live LLM generation, production recovery, or an operational automatic mode.
