from __future__ import annotations

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[3]
VERIFY = ROOT / "services" / "validation-worker" / "verify_lock.py"
LOCK = ROOT / "services" / "validation-worker" / "requirements.lock"


def test_sandbox_dependency_lock_contains_only_exact_pins():
    subprocess.run([sys.executable, str(VERIFY), str(LOCK), str(ROOT)], check=True)


def test_build_lock_verifier_rejects_unpinned_dependency(tmp_path):
    lock = tmp_path / "requirements.lock"
    lock.write_text("fastapi>=0.110\n", encoding="utf-8")
    result = subprocess.run([sys.executable, str(VERIFY), str(lock), str(ROOT)], capture_output=True, text=True)
    assert result.returncode != 0
    assert "Unpinned or invalid requirement" in result.stderr


def test_build_lock_verifier_rejects_duplicate_normalized_names(tmp_path):
    lock = tmp_path / "requirements.lock"
    lock.write_text("some_pkg==1.0\nsome-pkg==1.0\n", encoding="utf-8")
    result = subprocess.run([sys.executable, str(VERIFY), str(lock), str(ROOT)], capture_output=True, text=True)
    assert result.returncode != 0
    assert "Duplicate normalized requirement" in result.stderr


def test_build_lock_verifier_rejects_missing_dependency_from_requested_extra(tmp_path):
    lock = tmp_path / "requirements.lock"
    lines = [line for line in LOCK.read_text(encoding="utf-8").splitlines()
             if not line.lower().startswith("uvloop==")]
    lock.write_text("\n".join(lines) + "\n", encoding="utf-8")

    result = subprocess.run([sys.executable, str(VERIFY), str(lock), str(ROOT)],
                            capture_output=True, text=True)

    assert result.returncode != 0
    assert "Extra dependencies missing from lock for uvicorn[standard]" in result.stderr
