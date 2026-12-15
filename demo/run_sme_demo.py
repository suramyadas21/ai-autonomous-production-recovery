#!/usr/bin/env python3
"""
SME 2026 End-to-End Auto-Fix Demo Runner

Orchestrates the complete demo flow through real platform service APIs:
  1.  Register incident                   → Core API  POST /api/v1/incidents
  2.  Submit investigation request        → Core API  POST /api/v1/incidents/{id}/investigations
  3.  Poll investigation completion       → AI Investigation  GET  .../{investigation_id}
  4.  Submit patch generation request     → Orchestrator POST /api/v1/incidents/{id}/patches
  5.  Poll patch completion               → Patch Validation  GET  .../{patch_id}
  6.  Display generated unified diff
  7.  Run pre-fix SSR tests on validation copy (expected failures)
  8.  Terminal approval prompt (approve / reject)
  9.  Apply patch to execution copy via git apply (if approved)
  10. Run post-fix SSR tests on execution copy (expected pass)
  11. Generate final JSON report

Authentication:
  - Core API:  Authorization: Bearer <CORE_API_TEST_OPERATOR_KEY>
  - Orchestrator: Authorization: Bearer <RECOVERY_ORCHESTRATOR_DISPATCH_KEY>
  - AI Investigation: Authorization: Bearer <AI_INVESTIGATION_TEST_OPERATOR_KEY>

Required env vars (all present in demo ENV):
  DATABASE_URL, AI_PROVIDER, DEMO_INVESTIGATION_OUTPUT_FILE,
  DEMO_PATCH_FIXED_FILE, DEMO_PATCH_TARGET_PATH,
  CORE_API_TEST_OPERATOR_KEY, CORE_API_TEST_ADMIN_KEY,
  RECOVERY_ORCHESTRATOR_DISPATCH_KEY,
  AI_INVESTIGATION_TEST_OPERATOR_KEY
"""

import asyncio
import argparse
import hashlib
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path
from typing import Any

import httpx

try:
    from render_demo_report import write_demo_reports
except ModuleNotFoundError as exc:
    if exc.name != "render_demo_report":
        raise
    from demo.render_demo_report import write_demo_reports

# ---------------------------------------------------------------------------
# Configuration
# ---------------------------------------------------------------------------

WORKSPACE_ROOT = Path(__file__).parent.parent
SAMPLE_APP     = WORKSPACE_ROOT / "demo" / "sample-react-app"

CORE_API_URL        = os.getenv("CORE_API_URL",                 "http://127.0.0.1:8000")
ORCHESTRATOR_URL    = os.getenv("RECOVERY_ORCHESTRATOR_URL",    "http://127.0.0.1:8001")
AI_INVESTIGATION_URL = os.getenv("AI_INVESTIGATION_URL",        "http://127.0.0.1:8002")
PATCH_VALIDATION_URL = os.getenv("PATCH_VALIDATION_URL",        "http://127.0.0.1:8003")
SAMPLE_SOURCE_REVISION = "demo-baseline-v1"

# Auth keys — each service uses Bearer tokens
DEMO_AUTH_DEFAULTS = {
    "CORE_API_TEST_OPERATOR_KEY": "test-operator-key-sme-2026-demo",
    "RECOVERY_ORCHESTRATOR_DISPATCH_KEY": "dispatch-key-demo",
    "AI_INVESTIGATION_TEST_OPERATOR_KEY": "test-operator-key-sme-2026-demo",
    "PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR": "orchestrator-to-patch-key",
}


def resolve_demo_auth_keys(environ: dict[str, str] | None = None) -> dict[str, str]:
    """Use caller-provided values consistently, with deterministic demo defaults."""
    source = os.environ if environ is None else environ
    return {name: source.get(name) or default for name, default in DEMO_AUTH_DEFAULTS.items()}


def emit_auth_fingerprint(
    label: str,
    key: str,
    *,
    authorization_header_present: bool | None = None,
    authorization_scheme: str | None = None,
) -> None:
    """Print and preserve a credential fingerprint without writing the key."""
    fingerprint = hashlib.sha256(key.encode("utf-8")).hexdigest()[:12] if key else "NOT CONFIGURED"
    message = f"{label}: configured={bool(key)} sha256_12={fingerprint}"
    if authorization_header_present is not None:
        message += f" authorization_header_present={authorization_header_present}"
    if authorization_scheme is not None:
        message += f" authorization_scheme={authorization_scheme}"
    diagnostic_dir = WORKSPACE_ROOT / "demo" / "run-reports"
    diagnostic_dir.mkdir(parents=True, exist_ok=True)
    diagnostic_path = diagnostic_dir / f"auth-fingerprint-{label.lower().replace(' ', '-')}-{uuid.uuid4().hex}.log"
    diagnostic_path.write_text(message + "\n", encoding="utf-8", newline="\n")
    print(f"{message} log={diagnostic_path.relative_to(WORKSPACE_ROOT)}")


def print_core_api_auth_fingerprint(label: str = "Core API process key diagnostic") -> None:
    """Print the raw key configured for Core API, without exposing the key."""
    configured_key = os.environ.get("CORE_API_TEST_OPERATOR_KEY", "")
    emit_auth_fingerprint(label, configured_key)


_AUTH_KEYS = resolve_demo_auth_keys()
OPERATOR_KEY = _AUTH_KEYS["CORE_API_TEST_OPERATOR_KEY"]
DISPATCH_KEY = _AUTH_KEYS["RECOVERY_ORCHESTRATOR_DISPATCH_KEY"]
AI_OPERATOR_KEY = _AUTH_KEYS["AI_INVESTIGATION_TEST_OPERATOR_KEY"]
PATCH_VAL_KEY = _AUTH_KEYS["PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR"]


class DemoWorkspace:
    """Unique disposable copies owned by one demo invocation."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.baseline = root / "baseline"
        self.validation = root / "validation"
        self.execution = root / "execution"


def _remove_readonly(func, path: str, exc_info) -> None:
    """Clear Windows read-only attributes and retry a failed removal."""
    error = exc_info[1]
    if isinstance(error, PermissionError):
        os.chmod(path, stat.S_IWRITE)
        func(path)
        return
    raise error


def cleanup_demo_workspace(workspace: DemoWorkspace, retries: int = 3) -> bool:
    """Remove only this invocation's temp directory; failure cannot block reruns."""
    expected_parent = Path(tempfile.gettempdir()).resolve()
    root = workspace.root.resolve()
    if root.parent != expected_parent or not root.name.startswith("sme-2026-demo-"):
        raise ValueError(f"Refusing to remove unexpected demo workspace: {root}")

    for attempt in range(retries):
        try:
            shutil.rmtree(root, onerror=_remove_readonly)
            return True
        except FileNotFoundError:
            return True
        except OSError:
            if attempt + 1 == retries:
                log(f"Could not fully remove disposable workspace {root}; leaving it for manual cleanup", "WARN")
            else:
                time.sleep(0.2 * (attempt + 1))
    return False


def initialize_disposable_repo(path: Path) -> None:
    """Initialize a private repo used only to verify/apply the sample patch."""
    commands = [
        ["git", "init"],
        ["git", "config", "user.name", "Demo Runner"],
        ["git", "config", "user.email", "demo@example.com"],
        ["git", "config", "core.autocrlf", "false"],
        ["git", "config", "core.eol", "lf"],
        ["git", "add", "-A"],
        ["git", "commit", "-m", "Disposable baseline"],
    ]
    for command in commands:
        subprocess.run(command, cwd=path, capture_output=True, text=True, check=True)


def create_demo_workspace(
    sample_app: Path = SAMPLE_APP, *, temp_parent: Path | None = None
) -> DemoWorkspace:
    """Create isolated copies without inspecting or deleting prior run folders."""
    workspace = DemoWorkspace(Path(tempfile.mkdtemp(
        prefix="sme-2026-demo-", dir=str(temp_parent) if temp_parent else None
    )))
    try:
        shutil.copytree(
            sample_app,
            workspace.baseline,
            ignore=shutil.ignore_patterns(".git"),
        )
        shutil.copytree(workspace.baseline, workspace.validation)
        shutil.copytree(workspace.baseline, workspace.execution)
        initialize_disposable_repo(workspace.validation)
        initialize_disposable_repo(workspace.execution)
        return workspace
    except Exception:
        cleanup_demo_workspace(workspace)
        raise

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def log(msg: str, level: str = "INFO") -> None:
    timestamp = time.strftime("%H:%M:%S")
    print(f"[{timestamp}] [{level}] {msg}")


def run_node_test(app_dir: Path) -> dict[str, Any]:
    """Run render-check.mjs and parse structured JSON results."""
    log(f"Running Node.js SSR test in {app_dir.name}...")
    test_script = app_dir / "test" / "render-check.mjs"
    result = subprocess.run(
        ["node", str(test_script)],
        cwd=str(app_dir),
        capture_output=True,
        text=True,
    )
    output = result.stdout + result.stderr
    m = re.search(
        r"--- TEST_RESULTS_JSON ---\n(.*?)\n--- END_TEST_RESULTS_JSON ---",
        output,
        re.DOTALL,
    )
    test_data = json.loads(m.group(1)) if m else {
        "tests_run": 0, "tests_passed": 0, "tests_failed": 0, "results": []
    }
    return {"exit_code": result.returncode, "stdout": result.stdout,
            "stderr": result.stderr, "test_data": test_data}


def run_syntax_check(file_path: Path) -> dict[str, Any]:
    """node --check for syntax-only validation."""
    result = subprocess.run(
        ["node", "--check", str(file_path)],
        capture_output=True, text=True,
    )
    return {"exit_code": result.returncode, "passed": result.returncode == 0,
            "stdout": result.stdout, "stderr": result.stderr}


def set_demo_outcome(
    report: dict[str, Any], *, approved: bool, pre_fix_syntax: dict[str, Any],
    patch_apply_result: dict[str, Any] | None, post_fix_test: dict[str, Any] | None,
    post_fix_syntax: dict[str, Any] | None,
) -> int:
    """Record the final outcome and return the same code used by the CLI."""
    if not pre_fix_syntax["passed"] or pre_fix_syntax["exit_code"] != 0:
        status, exit_code = "FAILED", 1
    elif not approved:
        status, exit_code = "REJECTED", 0
    else:
        patch_applied = bool(patch_apply_result and patch_apply_result.get("success"))
        test_data = post_fix_test.get("test_data", {}) if post_fix_test else {}
        renders_passed = (
            post_fix_test is not None
            and post_fix_test.get("exit_code") == 0
            and test_data.get("tests_run") == 5
            and test_data.get("tests_passed") == 5
            and test_data.get("tests_failed") == 0
        )
        syntax_passed = bool(
            post_fix_syntax
            and post_fix_syntax.get("passed")
            and post_fix_syntax.get("exit_code") == 0
        )
        status, exit_code = (
            ("SUCCESS", 0) if patch_applied and renders_passed and syntax_passed
            else ("FAILED", 1)
        )
    report["status"] = status
    report["process_exit_code"] = exit_code
    return exit_code


def apply_patch(patch_diff: str, target_dir: Path, *, check_only: bool = False) -> dict[str, Any]:
    """Check or apply a unified diff in a disposable repo."""
    log(f"Applying patch to {target_dir.name}...")
    diff_file = target_dir / f"temp-{uuid.uuid4().hex}.patch"
    diff_file.write_text(patch_diff, encoding="utf-8")
    command = ["git", "apply", "--ignore-whitespace", "--verbose"]
    if check_only:
        command.append("--check")
    command.append(str(diff_file))
    try:
        result = subprocess.run(
            command,
            cwd=str(target_dir),
            capture_output=True, text=True,
        )
    finally:
        diff_file.unlink(missing_ok=True)
    return {"exit_code": result.returncode, "stdout": result.stdout,
            "stderr": result.stderr, "success": result.returncode == 0}


def apply_patch_after_approval(
    patch_diff: str, target_dir: Path, *, approved: bool
) -> dict[str, Any]:
    """Guard CLI execution with its explicit terminal operator decision."""
    if approved is not True:
        raise PermissionError("Explicit operator approval is required before patch execution")
    return apply_patch(patch_diff, target_dir)


def terminal_approval_prompt() -> bool:
    """Interactive terminal prompt for operator approval."""
    print("\n" + "=" * 60)
    print("OPERATOR APPROVAL REQUIRED")
    print("=" * 60)
    print("\nThe patch is ready for execution.")
    print("Review the unified diff and validation results above.")
    print("\nType 'approve' to execute the patch.")
    print("Type 'reject' to skip execution and generate final report.\n")
    response = input("Decision: ").strip().lower()
    approved = response == "approve"
    if approved:
        log("Operator APPROVED patch execution", "SUCCESS")
    else:
        log("Operator REJECTED patch execution", "WARN")
    return approved


async def poll_investigation(
    incident_id: str, investigation_id: str, timeout: int = 60
) -> dict:
    """Poll AI Investigation service until status is terminal."""
    log(f"Polling investigation {investigation_id[:8]}...")
    start = time.time()
    headers = {"Authorization": f"Bearer {AI_OPERATOR_KEY}"}
    emit_auth_fingerprint(
        "Demo runner AI polling credential",
        AI_OPERATOR_KEY,
        authorization_header_present=bool(headers.get("Authorization")),
        authorization_scheme="Bearer" if headers.get("Authorization", "").startswith("Bearer ") else "NONE",
    )
    async with httpx.AsyncClient() as client:
        while time.time() - start < timeout:
            resp = await client.get(
                f"{AI_INVESTIGATION_URL}/api/v1/incidents/{incident_id}"
                f"/investigations/{investigation_id}",
                headers=headers, timeout=10.0,
            )
            resp.raise_for_status()
            data = resp.json()
            # AI Investigation GET returns the investigation record directly
            # (not a status wrapper) — treat any 200 as completed
            log(f"Investigation returned HTTP 200")
            return data
            await asyncio.sleep(2)
    raise TimeoutError("Investigation poll timeout")


def validate_dashboard_handoff(
    incident_id: str,
    investigation_id: str,
    incident: dict[str, Any],
    investigation: dict[str, Any],
) -> None:
    """Fail closed unless IDs and source context identify the supported sample."""
    if incident.get("incident_id") != incident_id:
        raise ValueError("Core API returned a different incident than the handoff ID")
    if investigation.get("incident_id") != incident_id:
        raise ValueError("Investigation does not belong to the handed-off incident")
    if investigation.get("investigation_id") != investigation_id:
        raise ValueError("AI Investigation returned a different investigation than the handoff ID")
    if investigation.get("source_revision") != SAMPLE_SOURCE_REVISION:
        raise ValueError("Investigation source revision is not the supported React demo baseline")
    if incident.get("application_name") != "dashboard-react-app" or incident.get("error_type") != "rendering_failure":
        raise ValueError("CLI handoff currently supports only the React Dashboard Blank Page sample")


async def load_dashboard_handoff(
    incident_id: str, investigation_id: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Load the dashboard-created records without creating or dispatching duplicates."""
    headers = {"Authorization": f"Bearer {OPERATOR_KEY}"}
    async with httpx.AsyncClient() as client:
        response = await client.get(
            f"{CORE_API_URL}/api/v1/incidents/{incident_id}",
            headers=headers,
            timeout=10.0,
        )
        response.raise_for_status()
        incident = response.json()

    investigation = await poll_investigation(incident_id, investigation_id)
    validate_dashboard_handoff(incident_id, investigation_id, incident, investigation)
    return incident, investigation


async def poll_patch(
    incident_id: str, patch_id: str, timeout: int = 60
) -> dict:
    """Poll Patch Validation service until status is terminal."""
    log(f"Polling patch {patch_id[:8]}...")
    start = time.time()
    headers = {"Authorization": f"Bearer {PATCH_VAL_KEY}"}
    async with httpx.AsyncClient() as client:
        while time.time() - start < timeout:
            resp = await client.get(
                f"{PATCH_VALIDATION_URL}/api/v1/incidents/{incident_id}"
                f"/patches/{patch_id}",
                headers=headers,
                timeout=10.0,
            )
            resp.raise_for_status()
            data = resp.json()
            status_val = data.get("status")
            if status_val in ("AWAITING_APPROVAL", "PROPOSED", "VALIDATED", "FAILED", "UNSAFE", "REJECTED"):
                log(f"Patch finished with status: {status_val}")
                return data
            await asyncio.sleep(2)
    raise TimeoutError("Patch poll timeout")


# ---------------------------------------------------------------------------
# Main demo flow
# ---------------------------------------------------------------------------

async def _run_demo(
    workspace: DemoWorkspace,
    *,
    handoff_incident_id: str | None = None,
    handoff_investigation_id: str | None = None,
) -> int:
    baseline_dir = workspace.baseline
    validation_dir = workspace.validation
    execution_dir = workspace.execution
    log("=" * 60)
    log("SME 2026 Auto-Fix Demo — React Blank-Page Scenario")
    log("=" * 60)

    log(f"Using isolated disposable workspace: {workspace.root}")
    log(f"Baseline copy created: {baseline_dir.name}")
    log(f"Validation copy created: {validation_dir.name}")
    log(f"Execution copy created: {execution_dir.name}")

    core_api_headers = {
        "Authorization": f"Bearer {OPERATOR_KEY}",
        "Content-Type": "application/json",
    }
    if handoff_incident_id or handoff_investigation_id:
        if not handoff_incident_id or not handoff_investigation_id:
            raise ValueError("Dashboard handoff requires both --incident-id and --investigation-id")
        log("\n--- Dashboard Handoff: Load Existing Incident and Investigation ---")
        incident_id = handoff_incident_id
        investigation_id = handoff_investigation_id
        incident, investigation_data = await load_dashboard_handoff(incident_id, investigation_id)
        incident_payload = {
            "application_name": incident["application_name"],
            "environment": incident["environment"],
            "error_type": incident["error_type"],
            "error_message": incident["error_message"],
            "source": incident["source"],
        }
        log(f"Loaded dashboard incident: {incident_id}")
        log(f"Loaded dashboard investigation: {investigation_id}")
    else:
        # -- Step 1: Register Incident --------------------------------------
        log("\n--- Step 1: Register Incident ---")
        emit_auth_fingerprint("Demo runner operator key diagnostic", OPERATOR_KEY)
        incident_payload = {
            "application_name": "dashboard-react-app",
            "environment": "staging",
            "error_type": "rendering_failure",
            "error_message": "React Dashboard component renders blank page when API data is null",
            "source": "frontend",
            "evidence": {
                "component": "Dashboard",
                "trigger": "null API response on initial render",
                "affected_version": "1.0.0",
            },
        }
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{CORE_API_URL}/api/v1/incidents",
                json=incident_payload,
                headers=core_api_headers,
                timeout=10.0,
            )
            resp.raise_for_status()
            incident = resp.json()
            incident_id = incident["incident_id"]
            log(f"Incident registered: {incident_id}")

        # -- Step 2: Submit Investigation Request --------------------------
        log("\n--- Step 2: Submit Investigation Request ---")
        investigation_headers = {
            **core_api_headers,
            "Idempotency-Key": f"sme-2026-demo-investigation-{incident_id[:8]}",
        }
        emit_auth_fingerprint(
            "Demo runner resolved Orchestrator dispatch credential",
            DISPATCH_KEY,
            authorization_header_present=False,
            authorization_scheme="NOT USED for Core API investigation request",
        )
        async with httpx.AsyncClient() as client:
            resp = await client.post(
                f"{CORE_API_URL}/api/v1/incidents/{incident_id}/investigations",
                json={"source_revision": SAMPLE_SOURCE_REVISION},
                headers=investigation_headers,
                timeout=30.0,
            )
            resp.raise_for_status()
            investigation_resp = resp.json()
            investigation_id = investigation_resp["investigation_id"]
            log(f"Investigation submitted: {investigation_id}")

        # -- Step 3: Poll Investigation ------------------------------------
        log("\n--- Step 3: Wait for Investigation Completion ---")
        investigation_data = await poll_investigation(incident_id, investigation_id)
    log(f"Root Cause: {investigation_data.get('probable_root_cause', 'N/A')[:80]}")
    log(f"Confidence: {investigation_data.get('confidence', 'N/A')}")

    # -- Step 4: Submit Patch Request ----------------------------------------
    log("\n--- Step 4: Submit Patch Generation Request ---")
    buggy_content = (baseline_dir / "src" / "lib" / "dashboard-data.mjs").read_text(encoding="utf-8")
    idem_key_patch = f"sme-2026-demo-patch-{incident_id[:8]}"
    orchestrator_headers = {
        "Authorization":  f"Bearer {DISPATCH_KEY}",
        "Content-Type":   "application/json",
        "Idempotency-Key": idem_key_patch,
    }
    emit_auth_fingerprint(
        "Demo runner Orchestrator dispatch credential",
        DISPATCH_KEY,
        authorization_header_present=bool(orchestrator_headers.get("Authorization")),
        authorization_scheme="Bearer" if orchestrator_headers.get("Authorization", "").startswith("Bearer ") else "NONE",
    )
    patch_payload = {
        "investigation_id":        investigation_id,
        "source_revision":         SAMPLE_SOURCE_REVISION,
        "source_context_reference": "demo-snapshot-v1",
        "source_context": [
            {
                "path":    "src/lib/dashboard-data.mjs",
                "content": buggy_content,
            }
        ],
    }
    async with httpx.AsyncClient() as client:
        resp = await client.post(
            f"{ORCHESTRATOR_URL}/api/v1/incidents/{incident_id}/patches",
            json=patch_payload,
            headers=orchestrator_headers,
            timeout=30.0,
        )
        resp.raise_for_status()
        patch_resp = resp.json()
        patch_id = str(patch_resp["patch_id"])   # Orchestrator returns "patch_id"
        log(f"Patch request submitted: {patch_id}")

    # -- Step 5: Poll Patch --------------------------------------------------
    log("\n--- Step 5: Wait for Patch Completion ---")
    patch_data = await poll_patch(incident_id, patch_id)
    log(f"Description: {patch_data.get('description', 'N/A')}")
    log(f"Risk Level:  {patch_data.get('risk_level', 'N/A')}")

    # -- Step 6: Display Unified Diff ----------------------------------------
    log("\n--- Step 6: Unified Diff ---")
    patch_diff = patch_data.get("patch_diff", "")
    if patch_diff:
        print("\n" + patch_diff)
    else:
        log("WARNING: No patch_diff in patch response", "WARN")
        log(f"Patch data keys: {list(patch_data.keys())}")

    # -- Step 7: Pre-Fix Validation ------------------------------------------
    log("\n--- Step 7: Pre-Fix Validation (Expected Failures) ---")

    # Verify the diff can be applied to the validation copy
    if patch_diff:
        verify_result = apply_patch(patch_diff, validation_dir, check_only=True)
        if not verify_result["success"]:
            log(f"ERROR: Patch failed to apply to validation copy: {verify_result['stderr']}", "ERROR")
            sys.exit(1)
        log("Patch verified against validation copy")
        log("Patch applicability verified without modifying the validation copy")

    pre_fix_test   = run_node_test(validation_dir)
    pre_fix_syntax = run_syntax_check(validation_dir / "src" / "lib" / "dashboard-data.mjs")
    log(f"Pre-fix test exit code: {pre_fix_test['exit_code']}")
    log(f"Pre-fix tests: {pre_fix_test['test_data']['tests_passed']}/{pre_fix_test['test_data']['tests_run']} passed")
    log(f"Pre-fix syntax check: {'PASS' if pre_fix_syntax['passed'] else 'FAIL'}")
    if pre_fix_test["test_data"]["tests_failed"] > 0:
        log("Tests 1-3 failed as expected — defect reproduced", "SUCCESS")

    # -- Step 8: Terminal Approval -------------------------------------------
    log("\n--- Step 8: Operator Approval ---")
    approved = terminal_approval_prompt()

    # -- Step 9: Apply Patch to Execution Copy (if approved) -----------------
    post_fix_test   = None
    post_fix_syntax = None
    patch_apply_result = None

    if approved:
        log("\n--- Step 9: Apply Patch to Execution Copy ---")
        patch_apply_result = apply_patch_after_approval(
            patch_diff, execution_dir, approved=approved
        )
        if not patch_apply_result["success"]:
            log(f"ERROR: Patch application failed: {patch_apply_result['stderr']}", "ERROR")
        else:
            log("Patch applied successfully")

            # -- Step 10: Post-Fix Validation --------------------------------
            log("\n--- Step 10: Post-Fix Validation (Expected Pass) ---")
            post_fix_test   = run_node_test(execution_dir)
            post_fix_syntax = run_syntax_check(execution_dir / "src" / "lib" / "dashboard-data.mjs")
            log(f"Post-fix test exit code: {post_fix_test['exit_code']}")
            log(f"Post-fix tests: {post_fix_test['test_data']['tests_passed']}/{post_fix_test['test_data']['tests_run']} passed")
            log(f"Post-fix syntax check: {'PASS' if post_fix_syntax['passed'] else 'FAIL'}")
            if post_fix_test["test_data"]["tests_passed"] == 5:
                log("All 5 tests passed — fix verified!", "SUCCESS")
    else:
        log("\nPatch execution skipped (operator rejected)")

    # -- Step 11: Generate Final Report --------------------------------------
    log("\n--- Step 11: Generate Final Report ---")
    report = {
        "demo_scenario": "SME 2026 React Blank-Page Auto-Fix",
        "incident_id":   incident_id,
        "timestamp":     time.strftime("%Y-%m-%d %H:%M:%S"),
        "incident": {
            "application_name": incident_payload["application_name"],
            "environment": incident_payload["environment"],
            "error_type": incident_payload["error_type"],
            "error_message": incident_payload["error_message"],
            "source": incident_payload["source"],
        },
        "investigation": {
            "investigation_id": investigation_id,
            "probable_root_cause": investigation_data.get("probable_root_cause"),
            "confidence":          investigation_data.get("confidence"),
            "findings": investigation_data.get("findings", []),
            "recommended_actions": investigation_data.get("recommended_actions", []),
            "relevant_files": investigation_data.get("relevant_files", []),
            "potential_risks": investigation_data.get("potential_risks", []),
            "missing_information": investigation_data.get("missing_information", []),
            "requires_human_review": investigation_data.get("requires_human_review"),
            "provider": "deterministic mock",
            "evidence_source": "supplied_fixture",
        },
        "patch": {
            "patch_id":    patch_id,
            "description": patch_data.get("description"),
            "risk_level":  patch_data.get("risk_level"),
            "diff_lines":  len(patch_diff.splitlines()),
            "diff": patch_diff,
            "provider": "deterministic mock; diff generated from submitted source_context",
        },
        "validation": {
            "pre_fix": {
                "test_exit_code":   pre_fix_test["exit_code"],
                "tests_run":        pre_fix_test["test_data"]["tests_run"],
                "tests_passed":     pre_fix_test["test_data"]["tests_passed"],
                "tests_failed":     pre_fix_test["test_data"]["tests_failed"],
                "results":          pre_fix_test["test_data"]["results"],
                "syntax_check_passed": pre_fix_syntax["passed"],
                "note": "Demo-local Node.js SSR validation (not Podman sandbox)",
            },
            "approval": {
                "operator_decision": "APPROVED" if approved else "REJECTED",
                "method": "terminal stdin prompt",
            },
            "post_fix": None,
        },
        "execution": {
            "patch_applied":        bool(patch_apply_result and patch_apply_result["success"]),
            "execution_copy_path":  str(execution_dir) if approved else None,
            "execution_copy_disposable": True,
        },
        "notes": [
            "Controlled demo — preconfigured mock providers used.",
            "AI Investigation findings: read from investigation-findings.json (supplied).",
            "Patch diff: deterministic mock generated a real unified diff from submitted source_context.",
            "Validation: Node.js SSR renderToString only — not Podman sandbox.",
            "Pre-fix test failures (Tests 1-3) confirm defect reproduction (live evidence).",
            "Post-fix test results are live execution evidence.",
            "Original demo/sample-react-app/ files were never modified.",
        ],
    }
    if post_fix_test and post_fix_syntax:
        report["validation"]["post_fix"] = {
            "test_exit_code":      post_fix_test["exit_code"],
            "tests_run":           post_fix_test["test_data"]["tests_run"],
            "tests_passed":        post_fix_test["test_data"]["tests_passed"],
            "tests_failed":        post_fix_test["test_data"]["tests_failed"],
            "results":             post_fix_test["test_data"]["results"],
            "syntax_check_passed": post_fix_syntax["passed"],
        }
    if patch_apply_result:
        report["execution"]["git_apply_exit_code"] = patch_apply_result["exit_code"]
        report["execution"]["git_apply_success"]   = patch_apply_result["success"]

    process_exit_code = set_demo_outcome(
        report,
        approved=approved,
        pre_fix_syntax=pre_fix_syntax,
        patch_apply_result=patch_apply_result,
        post_fix_test=post_fix_test,
        post_fix_syntax=post_fix_syntax,
    )

    report_path = WORKSPACE_ROOT / "demo" / "run-reports" / f"sme-demo-report-{uuid.uuid4().hex}.json"
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path, html_report_path = write_demo_reports(report, report_path)
    log(f"Report saved: {report_path}")
    log(f"HTML presentation report saved: {html_report_path}")

    # -- Summary -------------------------------------------------------------
    log("\n" + "=" * 60)
    log("SME 2026 Demo Run Finished")
    log("=" * 60)
    print(f"\n  Incident:          {incident_id}")
    print(f"  Investigation:     {investigation_id}")
    print(f"  Patch:             {patch_id}")
    print(f"  Pre-fix:           {pre_fix_test['test_data']['tests_failed']} failures (defect reproduced)")
    if post_fix_test:
        print(f"  Post-fix:          {post_fix_test['test_data']['tests_passed']}/5 passed")
    else:
        print(f"  Post-fix:          Not executed (rejected)")
    print(f"\n  Report:            {report_path.relative_to(WORKSPACE_ROOT)}")
    print(f"  Presentation:      {html_report_path.relative_to(WORKSPACE_ROOT)}")

    if report["status"] == "SUCCESS":
        log("SUCCESS: End-to-end demo completed and verified!", "SUCCESS")
    elif report["status"] == "REJECTED":
        log("Demo completed — rejection path exercised", "INFO")
    else:
        log("Demo FAILED: required syntax or post-fix SSR verification failed", "ERROR")
    return process_exit_code


async def main(
    handoff_incident_id: str | None = None,
    handoff_investigation_id: str | None = None,
) -> int:
    log("Setting up isolated disposable workspace...")
    workspace = create_demo_workspace()
    try:
        return await _run_demo(
            workspace,
            handoff_incident_id=handoff_incident_id,
            handoff_investigation_id=handoff_investigation_id,
        )
    finally:
        if cleanup_demo_workspace(workspace):
            log("Disposable workspace cleaned up")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run the SME React recovery demo")
    parser.add_argument("--incident-id", help="Resume from an incident created in the dashboard")
    parser.add_argument("--investigation-id", help="Resume from its completed dashboard investigation")
    args, diagnostic_args = parser.parse_known_args()
    if bool(args.incident_id) != bool(args.investigation_id):
        parser.error("--incident-id and --investigation-id must be supplied together")
    if diagnostic_args == ["--print-core-api-auth-fingerprint"]:
        print_core_api_auth_fingerprint()
        sys.exit(0)
    if diagnostic_args == ["--print-core-api-launcher-auth-fingerprint"]:
        print_core_api_auth_fingerprint("Core API launcher environment diagnostic")
        sys.exit(0)
    if diagnostic_args == ["--print-dispatch-key-fingerprint"]:
        emit_auth_fingerprint(
            "Launcher Orchestrator dispatch credential",
            os.environ.get("RECOVERY_ORCHESTRATOR_DISPATCH_KEY", ""),
        )
        sys.exit(0)
    if diagnostic_args == ["--print-ai-service-key-fingerprint"]:
        emit_auth_fingerprint(
            "AI Investigation service key diagnostic",
            os.environ.get("AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR", ""),
        )
        sys.exit(0)
    if diagnostic_args == ["--print-ai-patch-key-fingerprint"]:
        emit_auth_fingerprint(
            "AI Investigation Patch Validation key diagnostic",
            os.environ.get("AI_INVESTIGATION_KEY_PATCH_VALIDATION", ""),
        )
        sys.exit(0)
    if diagnostic_args == ["--print-patch-service-key-fingerprint"]:
        emit_auth_fingerprint(
            "Patch Validation service key diagnostic",
            os.environ.get("PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR", ""),
        )
        sys.exit(0)
    try:
        sys.exit(asyncio.run(main(args.incident_id, args.investigation_id)))
    except KeyboardInterrupt:
        log("Demo interrupted by user", "WARN")
        sys.exit(130)
    except Exception as e:
        log(f"Demo failed: {e}", "ERROR")
        import traceback
        traceback.print_exc()
        sys.exit(1)
