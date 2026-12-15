from __future__ import annotations

import asyncio
import hashlib
import io
import json
import tarfile
import uuid
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from validation_worker.service import (
    Check,
    Checks,
    EngineResult,
    FakeValidationEngine,
    WorkerService,
    JobManifest,
    PodmanEngine,
    _digest,
    _bounded_evidence,
    _extract_snapshot,
    create_app,
    parse_job_timeout,
    validate_listener_host,
)


def _tar_bytes(entries):
    packed = io.BytesIO()
    with tarfile.open(fileobj=packed, mode="w") as archive:
        for name, kind, value in entries:
            info = tarfile.TarInfo(name)
            if kind == "file":
                data = value
                info.size = len(data)
                archive.addfile(info, io.BytesIO(data))
            elif kind == "dir":
                info.type = tarfile.DIRTYPE
                archive.addfile(info)
            else:
                info.type = tarfile.SYMTYPE if kind == "symlink" else tarfile.LNKTYPE
                info.linkname = value
                archive.addfile(info)
    return packed.getvalue()


def test_archive_extractor_accepts_safe_regular_tree(tmp_path):
    destination = tmp_path / "snapshot"
    destination.mkdir()

    _extract_snapshot(_tar_bytes([
        ("src", "dir", b""),
        ("src/app.py", "file", b"print('ok')\n"),
    ]), destination)

    assert (destination / "src" / "app.py").read_bytes() == b"print('ok')\n"


def test_archive_rejects_symlink_followed_by_nested_entry_before_writing(tmp_path):
    destination = tmp_path / "snapshot"
    destination.mkdir()
    outside = tmp_path / "outside"
    archive = _tar_bytes([
        ("escape", "symlink", str(outside)),
        ("escape/nested/file.txt", "file", b"must not escape"),
    ])

    with pytest.raises(ValueError, match="links are not permitted"):
        _extract_snapshot(archive, destination)

    assert list(destination.iterdir()) == []
    assert not outside.exists()


def test_archive_rejects_hardlinks(tmp_path):
    destination = tmp_path / "snapshot"
    destination.mkdir()
    with pytest.raises(ValueError, match="links are not permitted"):
        _extract_snapshot(_tar_bytes([("linked", "hardlink", "target")]), destination)
    assert list(destination.iterdir()) == []


@pytest.mark.parametrize("name", ["../escape", "/absolute/file", "safe/../escape", "safe//file"])
def test_archive_rejects_raw_traversal_absolute_and_unsafe_components(tmp_path, name):
    destination = tmp_path / "snapshot"
    destination.mkdir()
    with pytest.raises(ValueError, match="Unsafe snapshot archive path"):
        _extract_snapshot(_tar_bytes([(name, "file", b"x")]), destination)
    assert list(destination.iterdir()) == []


def test_archive_rejects_duplicate_normalized_paths(tmp_path):
    destination = tmp_path / "snapshot"
    destination.mkdir()
    with pytest.raises(ValueError, match="Duplicate normalized"):
        _extract_snapshot(_tar_bytes([
            ("folder", "dir", b""),
            ("folder/", "dir", b""),
        ]), destination)
    assert list(destination.iterdir()) == []


def _job(*, source_files: dict[str, bytes] | None = None, source_revision: str = "a" * 64) -> tuple[dict, bytes]:
    files = source_files or {"app.py": b"print('greenfield')\n"}
    archive_stream = io.BytesIO()
    with tarfile.open(fileobj=archive_stream, mode="w") as archive:
        for name, content in sorted(files.items()):
            info = tarfile.TarInfo(name)
            info.size = len(content)
            info.mode = 0o644
            archive.addfile(info, io.BytesIO(content))
    packed = archive_stream.getvalue()
    # Mirror source_snapshot's content-only tree manifest without writing fixtures.
    tree_hash = hashlib.sha256()
    for filename, content in sorted(files.items()):
        name = filename.encode()
        tree_hash.update(b"file\0" + len(name).to_bytes(8, "big") + name + (0o644).to_bytes(4, "big"))
        tree_hash.update(len(content).to_bytes(8, "big") + content)
    patch_id = str(uuid.uuid4())
    revision = source_revision
    patch_diff = "diff --git a/app.py b/app.py\n"
    fingerprint = hashlib.sha256(json.dumps({
        "patch_id": patch_id,
        "patch_version": 1,
        "source_revision": revision,
        "patch_diff": patch_diff,
    }, sort_keys=True, separators=(",", ":")).encode()).hexdigest()
    return ({
        "validation_id": str(uuid.uuid4()),
        "repository_identity": "greenfield-demo",
        "source_revision": revision,
        "resolved_commit_sha": revision,
        "snapshot_digest": tree_hash.hexdigest(),
        "exclusion_policy_version": "greenfield-demo-v1",
        "patch_id": patch_id,
        "patch_version": 1,
        "patch_fingerprint": fingerprint,
        "patch_diff": patch_diff,
        "permitted_paths": ["app.py"],
        "archive_sha256": hashlib.sha256(packed).hexdigest(),
    }, packed)


@pytest.mark.parametrize("length", [40, 64])
def test_manifest_accepts_canonical_git_commit_sha_lengths(length):
    manifest, _ = _job(source_revision="a" * length)
    parsed = JobManifest.model_validate(manifest)
    assert parsed.source_revision == "a" * length
    assert parsed.resolved_commit_sha == "a" * length


@pytest.mark.parametrize("field", ["snapshot_digest", "patch_fingerprint", "archive_sha256"])
@pytest.mark.parametrize("length", [40, 63, 65])
def test_manifest_requires_sha256_content_digests(field, length):
    manifest, _ = _job()
    manifest[field] = "a" * length
    with pytest.raises(ValidationError):
        JobManifest.model_validate(manifest)


@pytest.mark.parametrize("length", [39, 41, 63, 65])
def test_manifest_rejects_noncanonical_git_commit_sha_lengths(length):
    manifest, _ = _job(source_revision="a" * length)
    with pytest.raises(ValidationError):
        JobManifest.model_validate(manifest)


@pytest.mark.asyncio
async def test_fake_engine_accepts_verified_job_and_worker_cleans_workspace(tmp_path):
    manifest, archive = _job()
    engine = FakeValidationEngine()
    service = WorkerService(token="worker-secret", storage_root=tmp_path, engine=engine)

    result = await service.execute(json.dumps(manifest).encode(), archive)

    assert engine.calls == 1
    assert result.checks.unit.passed is True
    assert result.security_controls_passed is True
    assert result.cleanup_passed is True
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_worker_keeps_job_manifest_outside_unchanged_verified_snapshot(tmp_path):
    original_job_file = b"source-owned job.json\n"
    manifest, archive = _job(source_files={
        "app.py": b"print('greenfield')\n",
        "job.json": original_job_file,
    })

    class InspectingEngine(FakeValidationEngine):
        async def run(self, *, manifest, snapshot, job_file):
            assert _digest(snapshot) == manifest.snapshot_digest
            assert job_file.parent != snapshot
            assert (snapshot / "job.json").read_bytes() == original_job_file
            assert job_file.read_bytes() != original_job_file
            self.snapshot_digest_at_handoff = _digest(snapshot)
            self.original_file_at_handoff = (snapshot / "job.json").read_bytes()
            return await super().run(manifest=manifest, snapshot=snapshot, job_file=job_file)

    engine = InspectingEngine()
    service = WorkerService(token="worker-secret", storage_root=tmp_path, engine=engine)

    await service.execute(json.dumps(manifest).encode(), archive)

    assert engine.snapshot_digest_at_handoff == manifest["snapshot_digest"]
    assert engine.original_file_at_handoff == original_job_file
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_snapshot_transfer_and_content_fingerprints_are_verified(tmp_path):
    manifest, archive = _job()
    service = WorkerService(token="worker-secret", storage_root=tmp_path, engine=FakeValidationEngine())
    with pytest.raises(ValueError, match="transfer digest"):
        await service.execute(json.dumps(manifest).encode(), archive + b"tamper")
    manifest["snapshot_digest"] = "b" * 64
    with pytest.raises(ValueError, match="snapshot digest"):
        await service.execute(json.dumps(manifest).encode(), archive)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_patch_fingerprint_and_untrusted_fields_are_rejected(tmp_path):
    manifest, archive = _job()
    manifest["patch_diff"] += "modified"
    service = WorkerService(token="worker-secret", storage_root=tmp_path, engine=FakeValidationEngine())
    with pytest.raises(ValueError, match="fingerprint"):
        await service.execute(json.dumps(manifest).encode(), archive)
    manifest, archive = _job()
    manifest["command"] = "caller supplied command"
    with pytest.raises(Exception):
        await service.execute(json.dumps(manifest).encode(), archive)


@pytest.mark.asyncio
async def test_worker_fails_closed_when_security_or_cleanup_does_not_pass(tmp_path):
    manifest, archive = _job()
    service = WorkerService(token="worker-secret", storage_root=tmp_path,
                            engine=FakeValidationEngine(security=False))
    with pytest.raises(RuntimeError, match="security or cleanup"):
        await service.execute(json.dumps(manifest).encode(), archive)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_worker_cleans_snapshot_when_engine_raises(tmp_path):
    manifest, archive = _job()

    class RaisingEngine(FakeValidationEngine):
        async def run(self, **kwargs):
            raise RuntimeError("engine setup failed")

    service = WorkerService(token="worker-secret", storage_root=tmp_path, engine=RaisingEngine())
    with pytest.raises(RuntimeError, match="engine setup failed"):
        await service.execute(json.dumps(manifest).encode(), archive)
    assert list(tmp_path.iterdir()) == []


@pytest.mark.asyncio
async def test_cancellation_cleans_worker_snapshot(tmp_path):
    manifest, archive = _job()

    class HangingEngine(FakeValidationEngine):
        async def run(self, **kwargs):
            await asyncio.Event().wait()

    service = WorkerService(token="worker-secret", storage_root=tmp_path, engine=HangingEngine())
    task = asyncio.create_task(service.execute(json.dumps(manifest).encode(), archive))
    await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    assert list(tmp_path.iterdir()) == []


def test_worker_api_authenticates_and_accepts_only_job_content_type(tmp_path):
    manifest, archive = _job()
    engine = FakeValidationEngine()
    service = WorkerService(token="worker-secret", storage_root=tmp_path, engine=engine)
    client = TestClient(create_app(service), client=("127.0.0.1", 50001))
    body_manifest = json.dumps(manifest, separators=(",", ":")).encode()
    body = len(body_manifest).to_bytes(4, "big") + body_manifest + archive

    unauthenticated = client.get("/internal/v1/ready")
    assert unauthenticated.status_code == 401
    headers = {"Authorization": "Bearer worker-secret"}
    assert client.get("/internal/v1/ready", headers=headers).json() == {"ready": True}
    assert client.post("/internal/v1/jobs", content=body, headers=headers).status_code == 415
    response = client.post("/internal/v1/jobs", content=body,
                           headers={**headers, "Content-Type": "application/vnd.greenfield.validation-job"})
    assert response.status_code == 200
    assert response.json()["checks"]["unit"]["passed"] is True


def test_worker_api_rejects_non_loopback_peers(tmp_path):
    service = WorkerService(token="worker-secret", storage_root=tmp_path, engine=FakeValidationEngine())
    client = TestClient(create_app(service), client=("192.0.2.10", 50001))

    response = client.get("/internal/v1/ready", headers={"Authorization": "Bearer worker-secret"})

    assert response.status_code == 403


@pytest.mark.parametrize("host", ["0.0.0.0", "10.0.0.8", "worker.local"])
def test_listener_config_rejects_non_loopback_addresses(host):
    with pytest.raises(ValueError, match="loopback IP"):
        validate_listener_host(host)


@pytest.mark.parametrize(("host", "expected"), [("127.0.0.1", "127.0.0.1"), ("::1", "::1")])
def test_listener_config_accepts_loopback_addresses(host, expected):
    assert validate_listener_host(host) == expected


@pytest.mark.parametrize("value", ["0", "-1", "3601", "garbage", "1.5", "", "+5"])
def test_worker_timeout_rejects_invalid_or_excessive_values(value):
    with pytest.raises(ValueError):
        parse_job_timeout(value)


@pytest.mark.parametrize("value", ["1", "900", "3600"])
def test_worker_timeout_accepts_inclusive_boundaries(value):
    assert parse_job_timeout(value) == int(value)


@pytest.mark.parametrize("value", [0, -1, 3601, True, 1.5])
def test_podman_engine_rejects_out_of_range_timeout_configuration(tmp_path, value):
    with pytest.raises(ValueError, match="timeout"):
        PodmanEngine(socket_path=tmp_path / "podman.sock", image="image@sha256:" + "a" * 64,
                     timeout_seconds=value)


@pytest.mark.parametrize("value", [1, 3600])
def test_podman_engine_accepts_timeout_boundaries(tmp_path, value):
    engine = PodmanEngine(socket_path=tmp_path / "podman.sock", image="image@sha256:" + "a" * 64,
                          timeout_seconds=value)
    assert engine.timeout_seconds == value


def test_api_settings_enforce_tls_transport_and_timeout_cap(monkeypatch):
    from pydantic import ValidationError
    from shared.config import AppSettings

    monkeypatch.delenv("VALIDATION_WORKER_TIMEOUT_SECONDS", raising=False)
    assert AppSettings(_env_file=None).validation_worker_timeout_seconds == 900
    assert AppSettings(_env_file=None, validation_worker_url="https://worker.internal",
                       validation_worker_timeout_seconds=3600).validation_worker_timeout_seconds == 3600
    monkeypatch.setenv("VALIDATION_WORKER_TIMEOUT_SECONDS", "1800")
    assert AppSettings(_env_file=None).validation_worker_timeout_seconds == 1800
    monkeypatch.delenv("VALIDATION_WORKER_TIMEOUT_SECONDS", raising=False)
    with pytest.raises(ValidationError):
        AppSettings(_env_file=None, validation_worker_timeout_seconds=3601)
    with pytest.raises(ValidationError, match="HTTPS URL"):
        AppSettings(_env_file=None, validation_worker_url="http://worker.internal")


@pytest.mark.asyncio
async def test_podman_adapter_uses_fixed_hardened_container_policy(monkeypatch, tmp_path):
    manifest_data, _ = _job()
    source = tmp_path / "source"
    source.mkdir()
    (source / "app.py").write_text("print('greenfield')\n", encoding="utf-8")
    manifest_data["snapshot_digest"] = _digest(source)
    manifest = JobManifest.model_validate(manifest_data)
    job_file = tmp_path / "job.json"
    job_file.write_text("{}", encoding="utf-8")
    socket = tmp_path / "podman.sock"
    socket.touch()
    engine = PodmanEngine(socket_path=socket,
                          image="registry.example/greenfield@sha256:" + "d" * 64,
                          timeout_seconds=30)
    check = {"passed": True, "evidence": {"output": "ok"}}
    logs = json.dumps({
        "profile": {"name": "greenfield-python", "version": "1"},
        "checks": {name: check for name in ("unit", "integration", "contract", "security")},
    }).encode()
    calls = []

    async def fake_podman(*args, timeout=20):
        calls.append(args)
        if args[:2] == ("info", "--format"):
            return b'{"host":{"security":{"rootless":true},"cgroupVersion":"v2","cgroupControllers":["cpu","memory","pids"]}}'
        if args[:2] == ("image", "exists"):
            return b""
        if args[0] == "logs":
            return logs
        return b"0"

    monkeypatch.setattr(engine, "_podman", fake_podman)
    result = await engine.run(manifest=manifest, snapshot=source, job_file=job_file)

    assert result.security_controls_passed and result.cleanup_passed
    create = calls[next(i for i, call in enumerate(calls) if call[0] == "run")]
    for required in ("--network=none", "--user=65532:65532", "--read-only",
                     "--read-only-tmpfs=false", "--cap-drop=ALL",
                     "--security-opt=no-new-privileges", "--cpus=2", "--memory=2g",
                     "--pids-limit=256", "--timeout=30"):
        assert required in create
    assert any(arg.startswith("/workspace:rw,size=2147483648") for arg in create)
    assert calls[-1][:3] == ("rm", "--ignore", "--force")


@pytest.mark.parametrize("identity", [
    {"name": "greenfield-python", "version": "0"},
    {"name": "other-profile", "version": "1"},
    None,
])
@pytest.mark.asyncio
async def test_podman_rejects_missing_or_mismatched_profile_identity(monkeypatch, tmp_path, identity):
    manifest_data, _ = _job()
    source = tmp_path / "snapshot"
    source.mkdir()
    (source / "app.py").write_text("print('greenfield')\n", encoding="utf-8")
    manifest_data["snapshot_digest"] = _digest(source)
    manifest = JobManifest.model_validate(manifest_data)
    socket = tmp_path / "podman.sock"
    socket.touch()
    engine = PodmanEngine(socket_path=socket,
                          image="registry.example/greenfield@sha256:" + "d" * 64)
    check = {"passed": True, "evidence": {}}
    payload = {"checks": {name: check for name in ("unit", "integration", "contract", "security")}}
    if identity is not None:
        payload["profile"] = identity
    logs = json.dumps(payload).encode()
    calls = []

    async def fake_podman(*args, timeout=20):
        calls.append(args)
        if args[:2] == ("info", "--format"):
            return b'{"host":{"security":{"rootless":true},"cgroupVersion":"v2","cgroupControllers":["cpu","memory","pids"]}}'
        if args[:2] == ("image", "exists"):
            return b""
        if args[0] == "logs":
            return logs
        return b"0"

    monkeypatch.setattr(engine, "_podman", fake_podman)
    with pytest.raises(RuntimeError, match="profile identity mismatch"):
        await engine.run(manifest=manifest, snapshot=source, job_file=tmp_path / "job.json")
    assert calls[-1][:3] == ("rm", "--ignore", "--force")


@pytest.mark.asyncio
async def test_podman_timeout_kills_and_removes_the_container(monkeypatch, tmp_path):
    manifest_data, _ = _job()
    source = tmp_path / "snapshot"
    source.mkdir()
    (source / "app.py").write_text("print('greenfield')\n", encoding="utf-8")
    manifest_data["snapshot_digest"] = _digest(source)
    manifest = JobManifest.model_validate(manifest_data)
    socket = tmp_path / "podman.sock"
    socket.touch()
    engine = PodmanEngine(socket_path=socket,
                          image="registry.example/greenfield@sha256:" + "e" * 64,
                          timeout_seconds=1)
    calls = []

    async def fake_podman(*args, timeout=20):
        calls.append(args)
        if args[:2] == ("info", "--format"):
            return b'{"host":{"security":{"rootless":true},"cgroupVersion":"v2","cgroupControllers":["cpu","memory","pids"]}}'
        if args[0] == "wait":
            raise asyncio.TimeoutError
        return b"0"

    monkeypatch.setattr(engine, "_podman", fake_podman)
    with pytest.raises(RuntimeError, match="timed out"):
        await engine.run(manifest=manifest, snapshot=source, job_file=tmp_path / "job.json")
    assert any(call[0] == "kill" for call in calls)
    assert calls[-1][:3] == ("rm", "--ignore", "--force")


@pytest.mark.asyncio
async def test_podman_info_success_stdout_reaches_readiness_parser(monkeypatch, tmp_path):
    socket = tmp_path / "podman.sock"
    socket.touch()
    engine = PodmanEngine(socket_path=socket,
                          image="registry.example/greenfield@sha256:" + "f" * 64)
    commands = []

    class MockProcess:
        returncode = 0

        def __init__(self, stdout):
            self.stdout = stdout

        async def communicate(self):
            return self.stdout, b""

    async def mocked_create_subprocess_exec(*args, **kwargs):
        commands.append(args)
        if "info" in args:
            return MockProcess(
                b'{"host":{"security":{"rootless":true},"cgroupVersion":"v2",'
                b'"cgroupControllers":["cpu","memory","pids"]}}'
            )
        return MockProcess(b"")

    monkeypatch.setattr(asyncio, "create_subprocess_exec", mocked_create_subprocess_exec)

    assert await engine.is_ready() is True
    assert len(commands) == 2
    assert commands[0][-3:] == ("info", "--format", "json")
    assert commands[1][-3:] == ("image", "exists", engine.image)


@pytest.mark.asyncio
async def test_cancellation_reaps_podman_client_before_container_cleanup(monkeypatch, tmp_path):
    manifest_data, _ = _job()
    source = tmp_path / "snapshot"
    source.mkdir()
    (source / "app.py").write_text("print('greenfield')\n", encoding="utf-8")
    manifest_data["snapshot_digest"] = _digest(source)
    manifest = JobManifest.model_validate(manifest_data)
    socket = tmp_path / "podman.sock"
    socket.touch()
    engine = PodmanEngine(socket_path=socket,
                          image="registry.example/greenfield@sha256:" + "f" * 64)
    events = []
    never = asyncio.Event()

    class Process:
        def __init__(self, command):
            self.command = command
            self.returncode = 0 if command[-3:-1] == ("info", "--format") or command[-2:-1] == ("exists",) else None
            self.communications = 0

        async def communicate(self):
            self.communications += 1
            if "run" in self.command:
                if self.communications == 1:
                    events.append("run-client-start")
                    await never.wait()
                events.append("run-client-reaped")
                return b"", b""
            if "info" in self.command:
                return (b'{"host":{"security":{"rootless":true},"cgroupVersion":"v2",'
                        b'"cgroupControllers":["cpu","memory","pids"]}}'), b""
            return b"", b""

        def terminate(self):
            events.append("run-client-terminate")
            self.returncode = -15

        def kill(self):
            events.append("run-client-kill")
            self.returncode = -9

    async def mocked_create_subprocess_exec(*args, **kwargs):
        if "rm" in args:
            events.append("container-cleanup-start")
        return Process(args)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", mocked_create_subprocess_exec)
    task = asyncio.create_task(engine.run(manifest=manifest, snapshot=source, job_file=tmp_path / "job.json"))
    while "run-client-start" not in events:
        await asyncio.sleep(0)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert events.index("run-client-terminate") < events.index("run-client-reaped")
    assert events.index("run-client-reaped") < events.index("container-cleanup-start")


@pytest.mark.asyncio
async def test_cancellation_during_subprocess_creation_reaps_process_before_container_cleanup(
    monkeypatch, tmp_path
):
    manifest_data, _ = _job()
    source = tmp_path / "snapshot"
    source.mkdir()
    (source / "app.py").write_text("print('greenfield')\n", encoding="utf-8")
    manifest_data["snapshot_digest"] = _digest(source)
    manifest = JobManifest.model_validate(manifest_data)
    socket = tmp_path / "podman.sock"
    socket.touch()
    engine = PodmanEngine(socket_path=socket,
                          image="registry.example/greenfield@sha256:" + "f" * 64)
    events = []
    spawn_started = asyncio.Event()
    allow_spawn_to_finish = asyncio.Event()

    class Process:
        def __init__(self, command):
            self.command = command
            self.returncode = 0 if "info" in command or "exists" in command else None

        async def communicate(self):
            if "info" in self.command:
                return (b'{"host":{"security":{"rootless":true},"cgroupVersion":"v2",'
                        b'"cgroupControllers":["cpu","memory","pids"]}}'), b""
            if "run" in self.command:
                events.append("run-client-reaped")
                self.returncode = -15
            return b"", b""

        def terminate(self):
            events.append("run-client-terminated")

        def kill(self):
            self.returncode = -9

    async def mocked_create_subprocess_exec(*args, **kwargs):
        if "run" in args:
            events.append("run-spawn-started")
            spawn_started.set()
            await allow_spawn_to_finish.wait()
            events.append("run-spawn-finished")
        if "rm" in args:
            events.append("container-cleanup-started")
        return Process(args)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", mocked_create_subprocess_exec)
    task = asyncio.create_task(engine.run(manifest=manifest, snapshot=source, job_file=tmp_path / "job.json"))
    await spawn_started.wait()
    task.cancel("spawn-cancel")
    await asyncio.sleep(0)
    assert not task.done()
    allow_spawn_to_finish.set()

    with pytest.raises(asyncio.CancelledError) as cancelled:
        await task

    assert cancelled.value.args == ("spawn-cancel",)
    assert events.index("run-spawn-finished") < events.index("run-client-terminated")
    assert events.index("run-client-terminated") < events.index("run-client-reaped")
    assert events.index("run-client-reaped") < events.index("container-cleanup-started")


@pytest.mark.asyncio
async def test_repeated_cancellation_does_not_interrupt_container_cleanup_or_replace_original(
    monkeypatch, tmp_path
):
    manifest_data, _ = _job()
    source = tmp_path / "snapshot"
    source.mkdir()
    (source / "app.py").write_text("print('greenfield')\n", encoding="utf-8")
    manifest_data["snapshot_digest"] = _digest(source)
    manifest = JobManifest.model_validate(manifest_data)
    socket = tmp_path / "podman.sock"
    socket.touch()
    engine = PodmanEngine(socket_path=socket,
                          image="registry.example/greenfield@sha256:" + "f" * 64)
    run_started = asyncio.Event()
    cleanup_started = asyncio.Event()
    allow_cleanup_to_finish = asyncio.Event()
    events = []

    class Process:
        def __init__(self, command):
            self.command = command
            self.returncode = 0 if "info" in command or "exists" in command else None
            self.communications = 0

        async def communicate(self):
            self.communications += 1
            if "info" in self.command:
                return (b'{"host":{"security":{"rootless":true},"cgroupVersion":"v2",'
                        b'"cgroupControllers":["cpu","memory","pids"]}}'), b""
            if "run" in self.command and self.communications == 1:
                run_started.set()
                await asyncio.Event().wait()
            if "run" in self.command:
                self.returncode = -15
                events.append("run-client-reaped")
            if "rm" in self.command:
                await allow_cleanup_to_finish.wait()
                self.returncode = 0
                events.append("container-cleanup-finished")
            return b"", b""

        def terminate(self):
            events.append("run-client-terminated")

        def kill(self):
            self.returncode = -9

    async def mocked_create_subprocess_exec(*args, **kwargs):
        if "rm" in args:
            cleanup_started.set()
            events.append("container-cleanup-started")
        return Process(args)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", mocked_create_subprocess_exec)
    task = asyncio.create_task(engine.run(manifest=manifest, snapshot=source, job_file=tmp_path / "job.json"))
    await run_started.wait()
    task.cancel("original-cancel")
    await cleanup_started.wait()
    task.cancel("repeated-cancel")
    await asyncio.sleep(0)
    assert not task.done()
    allow_cleanup_to_finish.set()

    with pytest.raises(asyncio.CancelledError) as cancelled:
        await task

    assert cancelled.value.args == ("original-cancel",)
    assert events.index("run-client-reaped") < events.index("container-cleanup-started")
    assert events[-1] == "container-cleanup-finished"


@pytest.mark.asyncio
async def test_podman_rechecks_snapshot_digest_before_mount(monkeypatch, tmp_path):
    manifest_data, _ = _job()
    source = tmp_path / "snapshot"
    source.mkdir()
    source_file = source / "app.py"
    source_file.write_text("print('greenfield')\n", encoding="utf-8")
    manifest_data["snapshot_digest"] = _digest(source)
    manifest = JobManifest.model_validate(manifest_data)
    source_file.write_text("changed after worker verification\n", encoding="utf-8")
    socket = tmp_path / "podman.sock"
    socket.touch()
    engine = PodmanEngine(socket_path=socket,
                          image="registry.example/greenfield@sha256:" + "f" * 64)
    calls = []

    async def fake_podman(*args, timeout=20):
        calls.append(args)
        if args[:2] == ("info", "--format"):
            return b'{"host":{"security":{"rootless":true},"cgroupVersion":"v2","cgroupControllers":["cpu","memory","pids"]}}'
        if args[:2] == ("image", "exists"):
            return b""
        return b"0"

    monkeypatch.setattr(engine, "_podman", fake_podman)

    with pytest.raises(RuntimeError, match="changed before container mount"):
        await engine.run(manifest=manifest, snapshot=source, job_file=tmp_path / "job.json")

    assert not any(call[0] == "run" for call in calls)
    assert calls[-1][:3] == ("rm", "--ignore", "--force")


@pytest.mark.parametrize(
    ("wait_output", "expected_error"),
    [
        (b"1\n", "unsuccessfully"),
        (b"", "invalid exit status"),
        (b"unknown\n", "invalid exit status"),
        (b"+0\n", "invalid exit status"),
    ],
)
@pytest.mark.asyncio
async def test_podman_rejects_missing_malformed_or_nonzero_exit_even_with_passing_logs(
    monkeypatch, tmp_path, wait_output, expected_error
):
    manifest_data, _ = _job()
    source = tmp_path / "snapshot"
    source.mkdir()
    (source / "app.py").write_text("print('greenfield')\n", encoding="utf-8")
    manifest_data["snapshot_digest"] = _digest(source)
    manifest = JobManifest.model_validate(manifest_data)
    socket = tmp_path / "podman.sock"
    socket.touch()
    engine = PodmanEngine(socket_path=socket,
                          image="registry.example/greenfield@sha256:" + "e" * 64,
                          timeout_seconds=30)
    passing_check = {"passed": True, "evidence": {"output": "all checks passed"}}
    passing_logs = json.dumps({
        "profile": {"name": "greenfield-python", "version": "1"},
        "checks": {
            name: passing_check for name in ("unit", "integration", "contract", "security")
        },
    }).encode()
    calls = []

    async def fake_podman(*args, timeout=20):
        calls.append(args)
        if args[:2] == ("info", "--format"):
            return b'{"host":{"security":{"rootless":true},"cgroupVersion":"v2","cgroupControllers":["cpu","memory","pids"]}}'
        if args[:2] == ("image", "exists"):
            return b""
        if args[0] == "wait":
            return wait_output
        if args[0] == "logs":
            return passing_logs
        return b"0"

    monkeypatch.setattr(engine, "_podman", fake_podman)

    with pytest.raises(RuntimeError, match=expected_error):
        await engine.run(manifest=manifest, snapshot=source, job_file=tmp_path / "job.json")

    assert not any(call[0] == "logs" for call in calls)
    assert calls[-1][:3] == ("rm", "--ignore", "--force")


def test_bounded_worker_evidence_redacts_credential_material():
    value = "AKIA" + "Q" * 16
    check = Check(passed=False, evidence={"output": "token=" + value})
    checks = Checks(unit=check, integration=check, contract=check, security=check)
    result = _bounded_evidence(EngineResult(checks=checks, security_controls_passed=True,
                                             cleanup_passed=True))
    assert value not in result.checks.unit.evidence["output"]
    assert "[REDACTED]" in result.checks.unit.evidence["output"]
