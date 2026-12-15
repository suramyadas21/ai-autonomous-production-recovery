"""Opt-in live preflight for the implemented Human-Approved CLI demo.

Run with ``SME_E2E_PREFLIGHT=1 pytest -s tests/e2e/test_sme_demo_preflight.py``.
The run adds a uniquely identified incident to the configured demo database,
uses the CLI's temporary workspace, and requires an operator to type approval.
It never resets the database or edits the sample application.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx
import pytest


ROOT = Path(__file__).resolve().parents[2]
SERVICES = {
    "Core API": "http://127.0.0.1:8000",
    "Recovery Orchestrator": "http://127.0.0.1:8001",
    "AI Investigation": "http://127.0.0.1:8002",
    "Patch Validation": "http://127.0.0.1:8003",
}


def _tree_sha256(root: Path) -> str:
    digest = hashlib.sha256()
    for path in sorted(root.rglob("*")):
        if not path.is_file() or any(part in {".git", "node_modules"} for part in path.parts):
            continue
        relative = path.relative_to(root).as_posix().encode("utf-8")
        digest.update(len(relative).to_bytes(4, "big"))
        digest.update(relative)
        digest.update(path.read_bytes())
    return digest.hexdigest()


def _run_frontend(command: list[str]) -> None:
    result = subprocess.run(
        command,
        cwd=ROOT / "frontend",
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, (
        f"Frontend command failed ({result.returncode}): {' '.join(command)}\n"
        f"stdout:\n{result.stdout}\nstderr:\n{result.stderr}"
    )


def test_live_sme_human_approved_preflight() -> None:
    """Verify live services, API persistence, CLI recovery, UI build and reports."""
    if os.environ.get("SME_E2E_PREFLIGHT") != "1":
        pytest.skip("Set SME_E2E_PREFLIGHT=1 to run the live, stateful preflight")
    if not sys.stdin.isatty():
        pytest.fail("Run with pytest -s from an interactive terminal for explicit approval")

    sample_root = ROOT / "demo" / "sample-react-app"
    assert (sample_root / "node_modules" / "react").is_dir(), (
        "Sample app dependencies are absent; run npm ci in demo/sample-react-app first"
    )
    source_hash_before = _tree_sha256(sample_root)
    report_root = ROOT / "demo" / "run-reports"
    reports_before = {p.name for p in report_root.glob("sme-demo-report-*.json")}

    # Check liveness/readiness only. Patch Validation's /ready endpoint checks
    # API liveness, not its separately configured worker.
    for service, base_url in SERVICES.items():
        health = httpx.get(f"{base_url}/api/v1/health", timeout=3.0)
        assert health.status_code == 200, f"{service} health returned {health.status_code}"
        ready = httpx.get(f"{base_url}/api/v1/ready", timeout=3.0)
        assert ready.status_code == 200, f"{service} readiness returned {ready.status_code}"
        assert ready.json().get("status") == "ready", f"{service} is not ready: {ready.text}"

    dashboard = httpx.get("http://127.0.0.1:5173/", timeout=3.0)
    assert dashboard.status_code == 200, "Vite dashboard is not reachable"
    proxied_list = httpx.get("http://127.0.0.1:5173/api/v1/incidents", timeout=5.0)
    assert proxied_list.status_code == 200, (
        f"Vite-to-Core API proxy/auth failed: HTTP {proxied_list.status_code}"
    )

    # Ensure Core API auth and its database are usable before the CLI adds a
    # new incident and related workflow records to the existing demo DB.
    from demo.run_sme_demo import resolve_demo_auth_keys

    operator_key = resolve_demo_auth_keys()["CORE_API_TEST_OPERATOR_KEY"]
    headers = {"Authorization": f"Bearer {operator_key}"}
    listing = httpx.get(
        f"{SERVICES['Core API']}/api/v1/incidents", headers=headers, timeout=5.0
    )
    assert listing.status_code == 200, f"Core API operator auth/list failed: HTTP {listing.status_code}"
    core_ready = httpx.get(f"{SERVICES['Core API']}/api/v1/ready", timeout=5.0)
    assert core_ready.json().get("database") is True, "Core API database is not ready"

    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    assert npm, "npm is required for frontend verification"
    if os.name == "nt":
        _run_frontend(["cmd.exe", "/d", "/c", npm, "test"])
        _run_frontend(["cmd.exe", "/d", "/c", npm, "run", "build"])
    else:
        _run_frontend([npm, "test"])
        _run_frontend([npm, "run", "build"])

    # Inherits stdin/stdout: the operator must review the real diff and type
    # "approve" at the CLI's existing mandatory terminal gate.
    runner = ROOT / ".venv" / "Scripts" / "python.exe"
    if os.name != "nt" or not runner.is_file():
        runner = Path(sys.executable)
    result = subprocess.run(
        [str(runner), str(ROOT / "demo" / "run_sme_demo.py")],
        cwd=ROOT,
        check=False,
    )
    assert result.returncode == 0, f"CLI demo exited with {result.returncode}"

    new_reports = [
        p for p in report_root.glob("sme-demo-report-*.json")
        if p.name not in reports_before
    ]
    assert len(new_reports) == 1, f"Expected one new unique JSON report, found {len(new_reports)}"
    report_path = new_reports[0]
    report = json.loads(report_path.read_text(encoding="utf-8"))
    assert report.get("status") == "SUCCESS"
    assert report.get("process_exit_code") == 0
    assert report["validation"]["approval"]["operator_decision"] == "APPROVED"
    assert report["validation"]["approval"]["method"] == "terminal stdin prompt"
    assert report["execution"]["patch_applied"] is True
    assert report["execution"]["execution_copy_disposable"] is True
    assert report["validation"]["pre_fix"]["tests_run"] == 5
    assert report["validation"]["pre_fix"]["tests_passed"] == 2
    assert report["validation"]["pre_fix"]["tests_failed"] == 3
    post_fix = report["validation"]["post_fix"]
    assert post_fix["test_exit_code"] == 0
    assert post_fix["tests_run"] == 5
    assert post_fix["tests_passed"] == 5
    assert post_fix["tests_failed"] == 0
    assert report["validation"]["pre_fix"]["syntax_check_passed"] is True
    assert post_fix["syntax_check_passed"] is True
    assert report["patch"]["diff"], "No real patch diff was recorded"

    html_name = report.get("html_report")
    assert isinstance(html_name, str) and (ROOT / "demo" / "run-reports" / html_name).is_file()
    incident_id = report["incident_id"]
    persisted = httpx.get(
        f"{SERVICES['Core API']}/api/v1/incidents/{incident_id}",
        headers=headers,
        timeout=5.0,
    )
    assert persisted.status_code == 200, "The newly registered incident was not persisted"
    assert _tree_sha256(sample_root) == source_hash_before, "The original sample application changed"
