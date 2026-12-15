from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from validation_worker.profile import _execute_profile, run_profile


def _profile_input(tmp_path: Path) -> tuple[Path, Path]:
    mount = tmp_path / "mount"
    source = mount / "source"
    source.mkdir(parents=True)
    (source / "app.py").write_text("before\n", encoding="utf-8")
    patch = "diff --git a/app.py b/app.py\n--- a/app.py\n+++ b/app.py\n@@ -1 +1 @@\n-before\n+after\n"
    (mount / "job.json").write_text(json.dumps({
        "patch_diff": patch,
        "permitted_paths": ["app.py"],
    }), encoding="utf-8")
    return mount, tmp_path / "workspace"


def _successful_command(stdout: bytes = b""):
    return SimpleNamespace(returncode=0, stdout=stdout, stderr=b"")


def test_security_scan_failure_prevents_test_profile_execution(tmp_path):
    mount, workspace = _profile_input(tmp_path)
    calls = []

    def command_runner(argv, **kwargs):
        calls.append(argv[3:])
        if argv[3:5] == ["diff", "--name-only"]:
            return _successful_command(b"app.py\n")
        return _successful_command()

    def test_runner(*args):
        pytest.fail("test profile ran after security scan rejected the patched workspace")

    result = _execute_profile(
        mount, workspace, command_runner=command_runner, test_runner=test_runner,
        security_scanner=lambda root: {"passed": False, "evidence": {"finding_count": 1}},
    )

    assert result["checks"]["security"]["passed"] is False
    assert result["profile"] == {"name": "greenfield-python", "version": "1"}
    assert result["checks"]["unit"]["passed"] is False
    assert [call[0] for call in calls] == ["init", "add", "apply", "apply", "diff"]


@pytest.mark.parametrize(("name", "version"), [("other-profile", "1"), ("greenfield-python", "2")])
def test_profile_entrypoint_rejects_unrecognized_profile_identity(name, version, capsys):
    assert run_profile(["--profile", name, "--version", version]) != 0
    assert "unsupported_profile_identity" in capsys.readouterr().out


@pytest.mark.parametrize(("failed_command", "message"), [
    ("init", "initialization"),
    ("add", "staging"),
])
def test_workspace_setup_failures_raise_infrastructure_error(tmp_path, failed_command, message):
    mount, workspace = _profile_input(tmp_path)
    calls = []

    def command_runner(argv, **kwargs):
        args = argv[3:]
        calls.append(args[0])
        if args[0] == failed_command:
            return SimpleNamespace(returncode=1, stdout=b"", stderr=b"setup failed")
        return _successful_command(b"app.py\n" if args[:2] == ["diff", "--name-only"] else b"")

    def test_runner(*args):
        pytest.fail("tests must not execute after workspace setup failure")

    with pytest.raises(RuntimeError, match=message):
        _execute_profile(mount, workspace, command_runner=command_runner, test_runner=test_runner)
    expected = ["init"] if failed_command == "init" else ["init", "add"]
    assert calls == expected
