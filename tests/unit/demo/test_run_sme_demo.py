from __future__ import annotations

import importlib.util
import asyncio
import json
import stat
import subprocess
from pathlib import Path

import pytest
from demo.render_demo_report import render_demo_report, write_demo_reports


ROOT = Path(__file__).resolve().parents[3]
RUNNER_PATH = ROOT / "demo" / "run_sme_demo.py"
SPEC = importlib.util.spec_from_file_location("run_sme_demo", RUNNER_PATH)
assert SPEC is not None and SPEC.loader is not None
demo = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(demo)


def test_workspace_is_unique_and_does_not_remove_stale_git_copy(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    temp_root = tmp_path / "temp"
    temp_root.mkdir()
    monkeypatch.setattr(demo.tempfile, "gettempdir", lambda: str(temp_root))

    sample_app = tmp_path / "sample-react-app"
    (sample_app / "src").mkdir(parents=True)
    (sample_app / "src" / "app.mjs").write_text("export const value = 1;", encoding="utf-8")
    protected_sample_git = sample_app / ".git" / "objects" / "protected-object"
    protected_sample_git.parent.mkdir(parents=True)
    protected_sample_git.write_text("source history", encoding="utf-8")

    stale = tmp_path / "demo" / "validation-copy-run4" / ".git" / "objects" / "stale-object"
    stale.parent.mkdir(parents=True)
    stale.write_text("preserve this", encoding="utf-8")

    monkeypatch.setattr(demo, "initialize_disposable_repo", lambda _path: None)
    first = demo.create_demo_workspace(sample_app, temp_parent=temp_root)
    second = demo.create_demo_workspace(sample_app, temp_parent=temp_root)

    assert first.root != second.root
    assert (first.validation / "src" / "app.mjs").read_text(encoding="utf-8") == "export const value = 1;"
    assert not (first.baseline / ".git").exists()
    assert stale.read_text(encoding="utf-8") == "preserve this"
    assert demo.cleanup_demo_workspace(first)
    assert demo.cleanup_demo_workspace(second)
    assert stale.exists()


def test_cleanup_refuses_paths_outside_its_owned_temp_workspace(tmp_path: Path) -> None:
    outside = tmp_path / "user-evidence"
    outside.mkdir()
    marker = outside / "keep.txt"
    marker.write_text("keep", encoding="utf-8")

    with pytest.raises(ValueError, match="unexpected demo workspace"):
        demo.cleanup_demo_workspace(demo.DemoWorkspace(outside))

    assert marker.read_text(encoding="utf-8") == "keep"


def test_dashboard_handoff_requires_matching_sample_incident_and_investigation() -> None:
    incident_id = "incident-123"
    investigation_id = "investigation-456"
    incident = {
        "incident_id": incident_id,
        "application_name": "dashboard-react-app",
        "error_type": "rendering_failure",
    }
    investigation = {
        "incident_id": incident_id,
        "investigation_id": investigation_id,
        "source_revision": "demo-baseline-v1",
    }

    demo.validate_dashboard_handoff(incident_id, investigation_id, incident, investigation)

    investigation["incident_id"] = "another-incident"
    with pytest.raises(ValueError, match="does not belong"):
        demo.validate_dashboard_handoff(incident_id, investigation_id, incident, investigation)


def test_dashboard_handoff_rejects_unsupported_revision_and_incident() -> None:
    incident = {"incident_id": "i", "application_name": "dashboard-react-app", "error_type": "rendering_failure"}
    investigation = {"incident_id": "i", "investigation_id": "x", "source_revision": "unknown"}

    with pytest.raises(ValueError, match="source revision"):
        demo.validate_dashboard_handoff("i", "x", incident, investigation)

    investigation["source_revision"] = demo.SAMPLE_SOURCE_REVISION
    incident["application_name"] = "other-app"
    with pytest.raises(ValueError, match="only the React Dashboard"):
        demo.validate_dashboard_handoff("i", "x", incident, investigation)


def test_dashboard_handoff_loads_existing_records_without_creating_duplicates(monkeypatch) -> None:
    calls: list[str] = []
    incident = {
        "incident_id": "i",
        "application_name": "dashboard-react-app",
        "error_type": "rendering_failure",
    }
    investigation = {
        "incident_id": "i",
        "investigation_id": "x",
        "source_revision": demo.SAMPLE_SOURCE_REVISION,
    }

    class Response:
        def raise_for_status(self):
            return None

        def json(self):
            return incident

    class Client:
        async def __aenter__(self):
            return self

        async def __aexit__(self, *_args):
            return None

        async def get(self, url, **_kwargs):
            calls.append(f"GET {url}")
            return Response()

        async def post(self, url, **_kwargs):
            calls.append(f"POST {url}")
            raise AssertionError("handoff must not create an incident or investigation")

    monkeypatch.setattr(demo.httpx, "AsyncClient", Client)

    async def poll(_incident_id, _investigation_id):
        return investigation

    monkeypatch.setattr(demo, "poll_investigation", poll)
    actual_incident, actual_investigation = asyncio.run(demo.load_dashboard_handoff("i", "x"))

    assert actual_incident is incident
    assert actual_investigation is investigation
    assert len(calls) == 1 and calls[0].startswith("GET ")


def test_cleanup_handles_readonly_git_objects_in_owned_workspace(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(demo.tempfile, "gettempdir", lambda: str(tmp_path))
    workspace_root = tmp_path / "sme-2026-demo-readonly"
    readonly_object = workspace_root / "validation" / ".git" / "objects" / "packed-object"
    readonly_object.parent.mkdir(parents=True)
    readonly_object.write_text("disposable git data", encoding="utf-8")
    readonly_object.chmod(stat.S_IREAD)

    assert demo.cleanup_demo_workspace(demo.DemoWorkspace(workspace_root))
    assert not workspace_root.exists()


def test_patch_validation_uses_check_only_without_git_reset(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    target = tmp_path / "validation"
    target.mkdir()
    calls: list[list[str]] = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(demo.subprocess, "run", fake_run)
    result = demo.apply_patch("diff --git a/a b/a\n", target, check_only=True)

    assert result["success"]
    assert "--ignore-whitespace" in calls[0]
    assert "--check" in calls[0]
    assert "reset" not in calls[0]
    assert not list(target.glob("temp-*.patch"))


def test_unapproved_cli_patch_cannot_reach_execution(tmp_path: Path, monkeypatch) -> None:
    calls: list[bool] = []
    monkeypatch.setattr(demo, "apply_patch", lambda *_args, **_kwargs: calls.append(True))

    with pytest.raises(PermissionError, match="Explicit operator approval"):
        demo.apply_patch_after_approval("diff", tmp_path, approved=False)

    assert calls == []


def test_windows_service_launchers_forward_matching_service_keys() -> None:
    for launcher_name in ("start_services.cmd", "start_services_testenv.cmd"):
        launcher = (ROOT / "demo" / launcher_name).read_text(encoding="utf-8").upper()
        core_api = next(line for line in launcher.splitlines() if 'START "CORE API"' in line)
        orchestrator = next(line for line in launcher.splitlines() if 'START "ORCHESTRATOR"' in line)
        ai_investigation = next(line for line in launcher.splitlines() if 'START "AI INVESTIGATION"' in line)
        patch_validation = next(line for line in launcher.splitlines() if 'START "PATCH VALIDATION"' in line)

        assert "IF NOT DEFINED CORE_API_TEST_OPERATOR_KEY SET CORE_API_TEST_OPERATOR_KEY=TEST-OPERATOR-KEY-SME-2026-DEMO" in launcher
        assert "IF NOT DEFINED RECOVERY_ORCHESTRATOR_DISPATCH_KEY SET RECOVERY_ORCHESTRATOR_DISPATCH_KEY=DISPATCH-KEY-DEMO" in launcher
        assert "IF NOT DEFINED CORE_API_KEY_RECOVERY_ORCHESTRATOR SET CORE_API_KEY_RECOVERY_ORCHESTRATOR=ORCHESTRATOR-TO-CORE-API-KEY:OPERATOR" in launcher
        assert "IF NOT DEFINED PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR SET PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR=ORCHESTRATOR-TO-PATCH-KEY" in launcher
        assert "SET RECOVERY_ORCHESTRATOR_DISPATCH_KEY=" not in core_api
        assert "SET RECOVERY_ORCHESTRATOR_DISPATCH_KEY=" not in orchestrator
        assert "SET CORE_API_KEY_RECOVERY_ORCHESTRATOR=" not in core_api
        assert "SET CORE_API_KEY_RECOVERY_ORCHESTRATOR=" not in orchestrator
        assert "SET AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR=" not in orchestrator
        assert "SET AI_INVESTIGATION_KEY_RECOVERY_ORCHESTRATOR=" not in ai_investigation
        assert "SET PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR=" not in orchestrator
        assert "SET PATCH_VALIDATION_KEY_RECOVERY_ORCHESTRATOR=" not in patch_validation
        assert "SET AI_INVESTIGATION_KEY_PATCH_VALIDATION=" not in patch_validation
        assert "SET AI_INVESTIGATION_TEST_OPERATOR_KEY=" not in ai_investigation
        assert "IF NOT DEFINED AI_INVESTIGATION_KEY_PATCH_VALIDATION SET AI_INVESTIGATION_KEY_PATCH_VALIDATION=PATCH-TO-AI-KEY" in launcher
        if launcher_name == "start_services.cmd":
            assert "&& SET CORE_API_TEST_OPERATOR_KEY=" not in core_api
            assert "--PRINT-CORE-API-AUTH-FINGERPRINT" in core_api
        if launcher_name == "start_services_testenv.cmd":
            assert ".VENV\\SCRIPTS\\PYTHON.EXE" in launcher
            assert ".VENV-GREENFIELD-TEST" not in launcher


def test_combined_dashboard_launcher_shares_backend_environment_with_vite() -> None:
    launcher = (ROOT / "demo" / "start_dashboard_testenv.cmd").read_text(encoding="utf-8").upper()

    assert 'CALL "%ROOT%\\DEMO\\START_SERVICES_TESTENV.CMD"' in launcher
    assert 'START "SME DASHBOARD" CMD /K "CD /D %ROOT%\\FRONTEND && NPM RUN DEV"' in launcher
    assert "SET CORE_API_TEST_OPERATOR_KEY=" not in launcher


def test_runner_honors_the_same_operator_key_and_core_api_keeps_operator_role(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from core_api.auth import UserRole, _get_key_map

    custom_operator_key = "externally-configured-operator-key"
    monkeypatch.setenv("CORE_API_TEST_OPERATOR_KEY", custom_operator_key)

    resolved = demo.resolve_demo_auth_keys({"CORE_API_TEST_OPERATOR_KEY": custom_operator_key})
    authenticated = _get_key_map()[custom_operator_key]

    assert resolved["CORE_API_TEST_OPERATOR_KEY"] == custom_operator_key
    assert authenticated.role is UserRole.OPERATOR


def _outcome(*, pre_syntax=True, approved=True, apply=True, runs=5, passed=5,
             failed=0, render_exit=0, post_syntax=True):
    report = {}
    code = demo.set_demo_outcome(
        report,
        approved=approved,
        pre_fix_syntax={"passed": pre_syntax, "exit_code": 0 if pre_syntax else 1},
        patch_apply_result={"success": apply} if apply is not None else None,
        post_fix_test=(
            {"exit_code": render_exit, "test_data": {
                "tests_run": runs, "tests_passed": passed, "tests_failed": failed,
            }} if runs is not None else None
        ),
        post_fix_syntax=(
            {"passed": post_syntax, "exit_code": 0 if post_syntax else 1}
            if post_syntax is not None else None
        ),
    )
    return report, code


def test_required_syntax_failure_records_failed_and_nonzero_exit() -> None:
    report, code = _outcome(pre_syntax=False)
    assert report == {"status": "FAILED", "process_exit_code": 1}
    assert code == report["process_exit_code"]


def test_zero_of_five_render_checks_records_failed_and_nonzero_exit() -> None:
    report, code = _outcome(runs=0, passed=0, failed=0, render_exit=1)
    assert report["status"] == "FAILED"
    assert report["process_exit_code"] == code == 1


def test_nonzero_render_process_exit_records_failed() -> None:
    report, code = _outcome(render_exit=2)
    assert report["status"] == "FAILED"
    assert report["process_exit_code"] == code == 1


def test_post_fix_syntax_failure_records_failed_and_nonzero_exit() -> None:
    report, code = _outcome(post_syntax=False)
    assert report["status"] == "FAILED"
    assert report["process_exit_code"] == code == 1


def test_success_report_status_matches_process_exit_code() -> None:
    report, code = _outcome()
    assert report["status"] == "SUCCESS"
    assert report["process_exit_code"] == code == 0


def _html_report(status="SUCCESS", *, approval="APPROVED", post_fix=None):
    return {
        "demo_scenario": "SME recovery demo",
        "incident_id": "incident-123",
        "timestamp": "2026-12-10 10:00:00",
        "incident": {
            "application_name": "sample app",
            "environment": "staging",
            "error_type": "rendering_failure",
            "error_message": "Dashboard blank",
            "source": "frontend",
        },
        "investigation": {
            "probable_root_cause": "Null dashboard data was not handled",
            "confidence": 0.85,
            "findings": ["extractDashboardItems reads items"],
            "recommended_actions": ["Guard missing data"],
            "relevant_files": ["src/lib/dashboard-data.mjs"],
            "potential_risks": [],
            "provider": "deterministic mock",
            "evidence_source": "supplied_fixture",
            "requires_human_review": False,
        },
        "patch": {
            "description": "Handle missing dashboard data",
            "risk_level": "LOW",
            "diff": "- return data.items.map(...)\n+ if (!data) return [];",
            "provider": "deterministic mock; generated from submitted source_context",
        },
        "validation": {
            "approval": {"operator_decision": approval, "method": "terminal stdin prompt"},
            "pre_fix": {
                "test_exit_code": 1, "tests_run": 5, "tests_passed": 2,
                "tests_failed": 3, "syntax_check_passed": True,
                "results": [{"name": "null data check", "status": "FAIL", "error": "TypeError"}],
            },
            "post_fix": post_fix if post_fix is not None else {
                "test_exit_code": 0, "tests_run": 5, "tests_passed": 5,
                "tests_failed": 0, "syntax_check_passed": True,
                "results": [{"name": f"SSR check {i}", "status": "PASS", "error": None}
                            for i in range(1, 6)],
            },
        },
        "execution": {
            "patch_applied": approval == "APPROVED",
            "execution_copy_path": "C:/Temp/sme-demo/execution" if approval == "APPROVED" else None,
            "execution_copy_disposable": True,
            "execution_copy_retained": False,
            "git_apply_success": approval == "APPROVED",
            "git_apply_exit_code": 0 if approval == "APPROVED" else None,
        },
        "status": status,
        "process_exit_code": 0 if status == "SUCCESS" else 1,
    }


def test_html_report_escapes_dynamic_content() -> None:
    report = _html_report()
    report["incident"]["application_name"] = '<script>alert("x")</script>'
    report["patch"]["diff"] = "<img src=x onerror=alert(1)>"

    page = render_demo_report(report)

    assert "<script>alert" not in page
    assert "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;" in page
    assert "&lt;img src=x onerror=alert(1)&gt;" in page


def test_html_report_handles_missing_fields() -> None:
    page = render_demo_report({"status": "NOT VERIFIED"})

    assert "SME 2026 recovery demo" in page
    assert "Not recorded" in page
    assert "No SSR checks were recorded." in page


def test_html_report_visualizes_defect_reproduction_and_resolution() -> None:
    page = render_demo_report(_html_report())

    assert "Before and after" in page
    assert "3 failures" in page
    assert "2 passes" in page
    assert "0 failures" in page
    assert "5 passes" in page
    assert "Defect reproduced before the patch and resolved in post-fix verification." in page
    assert "bar-fail" in page and "bar-pass" in page


def test_html_report_timeline_shows_all_seven_stages_in_order() -> None:
    page = render_demo_report(_html_report())
    steps = (
        "Incident", "Investigation", "Patch Generation", "Pre-fix Validation",
        "Human Approval", "Disposable-copy Execution", "Post-fix Verification",
    )
    positions = [page.index(f"<strong>{step}</strong>") for step in steps]

    assert positions == sorted(positions)
    assert "class=\"timeline" in page
    assert "Applied to temporary execution copy" in page


def test_investigation_review_finding_does_not_override_operator_gate() -> None:
    report = _html_report()
    report["investigation"]["requires_human_review"] = False
    report["validation"]["approval"]["operator_decision"] = "APPROVED"

    page = render_demo_report(report)

    assert "requires_human_review</code> finding: <strong>False</strong>" in page
    assert "does not override the approval gate" in page
    assert "Explicit operator approval is required for every patch execution." in page
    assert "Operator explicitly approved" in page


def test_html_report_shows_rejected_approval_without_execution() -> None:
    report = _html_report(status="REJECTED", approval="REJECTED")
    report["validation"]["post_fix"] = None

    page = render_demo_report(report)

    assert "REJECTED" in page
    assert "No patch was applied to an execution copy." in page
    assert "explicit human decision" in page
    assert "Patch application: False" in page


def test_html_report_shows_failed_verification_details() -> None:
    report = _html_report(
        status="FAILED",
        post_fix={
            "test_exit_code": 1,
            "tests_run": 5,
            "tests_passed": 0,
            "tests_failed": 5,
            "syntax_check_passed": False,
            "results": [{"name": "SSR loading state", "status": "FAIL", "error": "Expected Loading"}],
        },
    )

    page = render_demo_report(report)

    assert "FAILED" in page
    assert "Tests: 5" in page
    assert "Passed: 0" in page
    assert "Expected Loading" in page
    assert "Syntax: FAIL" in page


def test_html_report_excludes_credentials_and_redacts_secret_patterns(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("PRESENTATION_TEST_SECRET", "unlabelled-secret-value")
    report = _html_report()
    report["operator_key"] = "not-allowlisted-secret"
    report["authorization_header"] = "Bearer header-secret"
    report["investigation"]["findings"].append({"api_key": "nested-secret-value"})
    report["patch"]["diff"] = (
        "Authorization: Bearer patch-secret\n"
        "API_KEY=api-secret\n"
        "sha256_12=deadbeef1234\n"
        "secret_value=embedded-secret\n"
        "unlabelled-secret-value"
    )

    page = render_demo_report(report)

    for secret in (
        "not-allowlisted-secret", "header-secret", "patch-secret", "api-secret",
        "deadbeef1234", "embedded-secret", "unlabelled-secret-value", "nested-secret-value",
    ):
        assert secret not in page
    assert "[REDACTED]" in page


def test_json_report_links_to_unique_html_report_without_overwriting(tmp_path: Path) -> None:
    report_path = tmp_path / "sme-demo-report-run-123.json"
    report = _html_report()

    json_path, html_path = write_demo_reports(report, report_path)

    assert json_path == report_path
    assert html_path == report_path.with_suffix(".html")
    saved_report = json.loads(json_path.read_text(encoding="utf-8"))
    assert saved_report["html_report"] == html_path.name
    assert saved_report["json_report"] == json_path.name
    assert json_path.name in html_path.read_text(encoding="utf-8")
    with pytest.raises(FileExistsError):
        write_demo_reports(_html_report(), report_path)
