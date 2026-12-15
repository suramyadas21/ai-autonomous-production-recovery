# SME 2026 Demo - React Blank-Page Auto-Fix Scenario

This directory contains a deliberately buggy React application used to demonstrate the Greenfield AI Production Recovery Platform's end-to-end automated incident investigation and patch generation capabilities.

## Scenario Overview

**Defect**: React Dashboard component renders a blank page when API data is `null`.

**Root Cause**: Missing null/undefined guards in `src/lib/dashboard-data.mjs` utility functions (`extractDashboardItems()` and `isDashboardReady()`). When these functions are called with `null` data during component initial render, they throw `TypeError`, causing React to unmount the component tree.

**Fix**: Add null guards to both functions that return safe default values (`[]` and `false` respectively).

## Directory Structure

```
demo/sample-react-app/
├── package.json                     # React 18.3 dependencies
├── package-lock.json                # Reproducible npm ci installation
├── src/
│   ├── lib/
│   │   ├── dashboard-data.mjs       # BUGGY version (no null guards)
│   │   └── dashboard-data-fixed.mjs # FIXED version (null guards added)
│   └── components/
│       └── Dashboard.mjs            # React component using dashboard-data utilities
├── test/
│   └── render-check.mjs             # 5 SSR tests (Tests 1-3 fail on buggy, all pass on fixed)
├── investigation-findings.json      # Preconfigured investigation output for mock provider
└── browser-console-error.txt        # Sample browser console error evidence
```

## Files

### Source Files

- **`src/lib/dashboard-data.mjs`**: Buggy implementation missing null guards on lines 14 and 26
- **`src/lib/dashboard-data-fixed.mjs`**: Fixed implementation with null guards
- **`src/components/Dashboard.mjs`**: React component using `React.createElement` (no JSX) for direct Node.js SSR compatibility

### Test Files

- **`test/render-check.mjs`**: Zero-dependency test runner with 5 SSR assertions
  - Tests 1-3: Verify null-safety (FAIL on buggy code, PASS on fixed)
  - Tests 4-5: Verify correct rendering with valid data (PASS on both)
  - Exit code 0 = all pass, 1 = one or more failures
  - Emits structured JSON output for demo runner parsing

### Demo Configuration Files

- **`investigation-findings.json`**: Structured `InvestigationOutput` fields read by `MockAIProvider` when `DEMO_INVESTIGATION_OUTPUT_FILE` is set
- **`browser-console-error.txt`**: Sample browser console error evidence (supplied, not live-captured)

## Verification Method

**React SSR via `renderToString`** — NOT full browser/client-side rendering.

This validates component behavior at the server-render level only. The demo runner:
1. Runs `node test/render-check.mjs` to execute SSR tests
2. Runs `node --check src/lib/dashboard-data.mjs` for syntax validation
3. Labels results as "demo-local Node.js validation (not Podman sandbox)"

The successful SSR HTML output can be saved to a file and opened in a browser during the demo to show the final rendered state.

## Running Tests Manually

### Pre-fix (Buggy Version)

```bash
cd demo/sample-react-app
node test/render-check.mjs
```

**Expected**: Tests 1-3 fail (TypeError on null data), Tests 4-5 pass. Exit code 1.

### Post-fix (Fixed Version)

1. Apply the patch:
   ```bash
   git apply path/to/generated.patch
   ```

2. Run tests again:
   ```bash
   node test/render-check.mjs
   ```

**Expected**: All 5 tests pass. Exit code 0.

## Integration with Platform

The SME 2026 demo runner (`demo/run_sme_demo.py`) orchestrates the complete flow:

1. **Register Incident**: POST `/api/v1/incidents` (Core API)
2. **Submit Investigation**: POST `/api/v1/incidents/{id}/investigations` (Core API → Orchestrator → AI Investigation)
3. **Poll Investigation**: GET `/api/v1/incidents/{id}/investigations/{investigation_id}` (AI Investigation)
4. **Submit Patch Request**: POST `/api/v1/incidents/{id}/patches` (Orchestrator → Patch Validation)
5. **Poll Patch**: GET `/api/v1/incidents/{id}/patches/{patch_id}` (Patch Validation)
6. **Display Patch Diff**: Shows unified diff targeting `src/lib/dashboard-data.mjs`
7. **Pre-Fix Validation**: Runs tests on validation copy (expect 3 failures)
8. **Terminal Approval**: Operator types `approve` or `reject`
9. **Apply Patch**: Uses `git apply` on execution copy (if approved)
10. **Post-Fix Validation**: Runs tests on execution copy (expect 0 failures)
11. **Generate Report**: JSON report with structured results

## Environment Variables (Demo Runner)

```bash
DATABASE_URL=sqlite+aiosqlite:///./demo/sme-demo.db
AI_PROVIDER=mock
DEMO_INVESTIGATION_OUTPUT_FILE=demo/sample-react-app/investigation-findings.json
DEMO_PATCH_FIXED_FILE=demo/sample-react-app/src/lib/dashboard-data-fixed.mjs
DEMO_PATCH_TARGET_PATH=src/lib/dashboard-data.mjs
CORE_API_TEST_OPERATOR_KEY=test-operator-key-sme-2026-demo
CORE_API_TEST_ADMIN_KEY=test-admin-key-sme-2026-demo
AI_INVESTIGATION_TEST_OPERATOR_KEY=test-operator-key-sme-2026-demo
```

## Original Files Never Modified

The demo runner creates three copies:

1. **Baseline** (`demo/baseline/`): Read-only copy of `sample-react-app/`, never patched
2. **Validation** (`demo/validation-copy/`): Disposable copy #1, patch applied for verification
3. **Execution** (`demo/execution-copy/`): Disposable copy #2, patch applied after approval

The original `demo/sample-react-app/` directory is never modified by the demo runner.

## Approval and Rejection Paths

### Approve Path

1. Terminal prompt: operator types `approve`
2. Demo runner applies patch to execution copy using `git apply`
3. Post-fix tests run (all 5 pass)
4. Final report includes post-fix validation results

### Reject Path

1. Terminal prompt: operator types `reject`
2. Demo runner skips patch application
3. No post-fix tests run
4. Final report shows `"operator_decision": "REJECTED"`, `"patch_applied": false`

Both paths generate a complete `sme-demo-report.json`.

## Notes

- **Mock Providers**: Both AI Investigation and Patch Validation use mock providers in demo mode. The investigation reads from `investigation-findings.json`, and patch generation creates a real unified diff from `dashboard-data-fixed.mjs`.
- **No Browser Automation**: This demo does NOT use Puppeteer or Playwright. SSR verification is Node.js-only.
- **Git Required**: The demo runner uses `git apply` to apply patches. Git must be installed and available on PATH.
- **Node.js Required**: Node.js v24+ required for running SSR tests.

## Running the Full Demo

From the project root:

```bash
python demo/run_sme_demo.py
```

Ensure all platform services are running before executing the demo.

## Expected Output

- **Incident registered**: UUID incident ID
- **Investigation complete**: Root cause identified, confidence 0.85
- **Patch generated**: Real unified diff with added null guards
- **Pre-fix validation**: 3 tests fail (defect reproduced)
- **Approval prompt**: Operator decision required
- **Post-fix validation** (if approved): All 5 tests pass
- **Final report**: `demo/sme-demo-report.json`

---

**Demo Scenario**: SME 2026 React Blank-Page Auto-Fix
**Platform**: Greenfield AI Production Recovery Platform
**Validation Method**: React SSR (renderToString) + Node.js syntax check
**Approval Method**: Terminal stdin prompt
**Execution**: git apply on disposable copies
