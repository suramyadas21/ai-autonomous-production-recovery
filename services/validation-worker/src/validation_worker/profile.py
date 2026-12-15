"""Fixed in-container profile entrypoint; never reads caller-selected commands."""

from __future__ import annotations

import json
import argparse
import os
import signal
import shutil
import subprocess
import sys
import threading
import time
from pathlib import Path

from patch_validation.validation.source_snapshot import PatternSecretScanner, _is_excluded

_MAX = 4 * 1024
_PROFILE = "greenfield-python"
_VERSION = "1"


def _run(name: str, argv: list[str], cwd: Path, timeout: int = 300) -> dict:
    started = time.monotonic()
    process = None
    retained = bytearray()
    overflow = False
    try:
        process = subprocess.Popen(argv, cwd=cwd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, shell=False, start_new_session=True,
                                   env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
                                        "HOME": "/workspace", "PYTHONDONTWRITEBYTECODE": "1",
                                        "PYTHONNOUSERSITE": "1", "TMPDIR": "/workspace/.tmp"})

        def drain() -> None:
            nonlocal overflow
            assert process is not None and process.stdout is not None
            while chunk := process.stdout.read(4096):
                room = _MAX - len(retained)
                if room > 0:
                    retained.extend(chunk[:room])
                if len(chunk) > room:
                    overflow = True

        reader = threading.Thread(target=drain, daemon=True)
        reader.start()
        try:
            return_code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()
            reader.join()
            return {"passed": False, "evidence": {"timeout": True,
                    "output": retained.decode("utf-8", "replace")}}
        try:
            # Do not leave test-spawned background processes in the disposable container.
            os.killpg(process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass
        reader.join()
        out = retained.decode("utf-8", "replace")
        return {"passed": return_code == 0 and not overflow, "evidence": {"exit_code": return_code,
                "output_limit_exceeded": overflow, "duration_seconds": round(time.monotonic() - started, 3),
                "output": out}}
    except OSError as exc:
        raise RuntimeError("Trusted validation command could not start") from exc


def _security_scan(root: Path) -> dict:
    scanner = PatternSecretScanner()
    findings: list[str] = []
    for path in sorted(root.rglob("*")):
        relative = path.relative_to(root).as_posix()
        if not path.is_file() or path.is_symlink() or _is_excluded(Path(relative)):
            continue
        try:
            if path.stat().st_size > 32 * 1024 * 1024:
                findings.append(relative)
                continue
            content = path.read_bytes()
        except OSError:
            raise RuntimeError("Trusted security scanner could not read workspace")
        detected = scanner.scan(relative, content)
        if detected:
            findings.append(path.relative_to(root).as_posix())
    return {"passed": not findings, "evidence": {"finding_count": len(findings), "paths": findings[:100]}}


def _execute_profile(mount: Path, workspace: Path, *, command_runner=subprocess.run,
                     test_runner=_run, security_scanner=_security_scan) -> dict:
    source = mount / "source"
    job = json.loads((mount / "job.json").read_text(encoding="utf-8"))
    if workspace.exists():
        for child in workspace.iterdir():
            if child.is_dir() and not child.is_symlink():
                shutil.rmtree(child)
            else:
                child.unlink()
    else:
        workspace.mkdir()
    (workspace / ".tmp").mkdir(parents=True, exist_ok=True)
    for child in source.iterdir():
        dest = workspace / child.name
        if child.is_dir() and not child.is_symlink():
            shutil.copytree(child, dest, symlinks=True)
        elif child.is_symlink():
            dest.symlink_to(os.readlink(child))
        else:
            shutil.copy2(child, dest)
    initialized = command_runner(["git", "-C", str(workspace), "init", "-q"],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, shell=False)
    if initialized.returncode != 0:
        raise RuntimeError("Trusted workspace initialization failed")
    staged = command_runner(["git", "-C", str(workspace), "add", "--all"],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, shell=False)
    if staged.returncode != 0:
        raise RuntimeError("Trusted workspace staging failed")
    patch = job["patch_diff"].encode("utf-8")
    check = command_runner(["git", "-C", str(workspace), "apply", "--check", "--"],
                           input=patch, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           check=False, shell=False)
    results = {name: {"passed": False, "evidence": {"error": "patch_apply_failed"}}
               for name in ("unit", "integration", "contract")}
    results["security"] = {"passed": False, "evidence": {"error": "not_run"}}
    if check.returncode == 0:
        applied = command_runner(["git", "-C", str(workspace), "apply", "--"], input=patch,
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT, check=False, shell=False)
        if applied.returncode == 0:
            changed = command_runner(["git", "-C", str(workspace), "diff", "--name-only", "--"],
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE, check=False, shell=False)
            if changed.returncode != 0:
                raise RuntimeError("Trusted changed-path verification failed")
            paths = {p for p in changed.stdout.decode("utf-8", "replace").splitlines() if p}
            permitted = set(job["permitted_paths"])
            if paths and paths <= permitted:
                results["security"] = security_scanner(workspace)
                if results["security"].get("passed"):
                    results["unit"] = test_runner("unit", [sys.executable, "-m", "pytest", "tests/unit", "-q"], workspace, 600)
                    results["integration"] = test_runner("integration", [sys.executable, "-m", "pytest", "tests/integration", "-q"], workspace, 600)
                    results["contract"] = test_runner("contract", [sys.executable, "-m", "pytest", "tests/contract", "-q"], workspace, 600)
            else:
                results["security"] = {"passed": False, "evidence": {"error": "patch_path_scope_failed"}}
    return {"profile": {"name": _PROFILE, "version": _VERSION}, "checks": results}


def run_profile(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--profile", required=True)
    parser.add_argument("--version", required=True)
    arguments = parser.parse_args(argv)
    if arguments.profile != _PROFILE or arguments.version != _VERSION:
        print(json.dumps({"error": "unsupported_profile_identity"}, separators=(",", ":")))
        return 78
    payload = _execute_profile(Path("/run/validation"), Path("/workspace"))
    print(json.dumps(payload, separators=(",", ":")))
    return 0


if __name__ == "__main__":
    raise SystemExit(run_profile())
