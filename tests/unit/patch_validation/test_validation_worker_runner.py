from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from patch_validation.validation.runner import WorkerValidationRunner, ValidationContext
from patch_validation.validation.source_snapshot import SourceSnapshot


class _Response:
    status_code = 200

    def __init__(self, payload=None):
        self.payload = payload or {"ready": True}

    def json(self):
        return self.payload

    def raise_for_status(self):
        return None


@pytest.mark.asyncio
async def test_api_runner_transfers_snapshot_and_verified_job(monkeypatch, tmp_path):
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("value = 1\n", encoding="utf-8")
    snapshot = SourceSnapshot("greenfield-demo", "a" * 64, "a" * 64,
                              "b" * 64, "greenfield-demo-v1", source, None)
    check = {"passed": True, "evidence": {"fixture": "fake"}}
    result_payload = {"checks": {name: check for name in ("unit", "integration", "contract", "security")}}
    calls = []

    class FakeClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def get(self, url, **kwargs):
            calls.append(("get", url, kwargs))
            return _Response()

        async def post(self, url, **kwargs):
            calls.append(("post", url, kwargs))
            return _Response(result_payload)

    monkeypatch.setattr("patch_validation.validation.runner.httpx.AsyncClient", FakeClient)
    runner = WorkerValidationRunner("https://worker.internal", "token")
    context = ValidationContext(snapshot=snapshot, patch_id="patch-id", patch_version=2,
                                patch_fingerprint="c" * 64, source_revision="a" * 64,
                                patch_diff="diff --git a/app.py b/app.py\n", permitted_paths=("app.py",),
                                validation_id="validation-id")

    result = await runner.run(context=context)

    assert result.unit.passed is True
    method, url, request = calls[-1]
    assert method == "post" and url == "https://worker.internal/internal/v1/jobs"
    assert request["headers"]["Content-Type"] == "application/vnd.greenfield.validation-job"
    body = request["content"]
    manifest_length = int.from_bytes(body[:4], "big")
    manifest = json.loads(body[4:4 + manifest_length])
    archive = body[4 + manifest_length:]
    assert manifest["validation_id"] == "validation-id"
    assert manifest["patch_version"] == 2
    assert manifest["archive_sha256"] == hashlib.sha256(archive).hexdigest()
    assert b"value = 1" in archive


def test_runner_refuses_http_and_missing_authentication():
    assert WorkerValidationRunner("http://worker.internal", "token").is_available is False
    assert WorkerValidationRunner("https://worker.internal", "").is_available is False
    assert WorkerValidationRunner("https://user:password@worker.internal", "token").is_available is False
    assert WorkerValidationRunner("https://worker.internal?downgrade=1", "token").is_available is False
    assert WorkerValidationRunner("https://worker.internal:invalid", "token").is_available is False


@pytest.mark.parametrize("timeout", [0, -1, 3601, True, 1.5])
def test_runner_rejects_invalid_timeout_configuration(timeout):
    with pytest.raises(ValueError, match="timeout"):
        WorkerValidationRunner("https://worker.internal", "token", timeout_seconds=timeout)


@pytest.mark.parametrize("timeout", [1, 900, 3600])
def test_runner_accepts_timeout_boundaries(timeout):
    runner = WorkerValidationRunner("https://worker.internal", "token", timeout_seconds=timeout)
    assert runner.timeout_seconds == timeout
