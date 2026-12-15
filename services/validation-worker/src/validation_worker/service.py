"""Authenticated isolated validation worker API and engine boundary."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import os
import re
import stat
import tarfile
import tempfile
import uuid
from pathlib import Path, PurePosixPath
from typing import Protocol

from fastapi import FastAPI, Header, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

_MAX_MANIFEST = 128 * 1024
_MAX_ARCHIVE = 272 * 1024 * 1024
_MAX_SNAPSHOT_BYTES = 256 * 1024 * 1024
_MAX_FILES = 30_000
_MAX_FILE = 32 * 1024 * 1024
_MAX_OUTPUT = 32 * 1024
_REPO = "greenfield-demo"
_PROFILE_ID = "greenfield-python"
_PROFILE_VERSION = "1"
_MAX_JOB_TIMEOUT_SECONDS = 3600
_GIT_COMMIT = re.compile(r"^(?:[0-9a-f]{40}|[0-9a-f]{64})$")
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


def parse_job_timeout(value: str) -> int:
    """Parse the worker timeout with a hard code-owned maximum."""
    if not isinstance(value, str) or not re.fullmatch(r"[0-9]+", value):
        raise ValueError("Validation worker timeout must be a positive integer")
    timeout = int(value)
    if not 1 <= timeout <= _MAX_JOB_TIMEOUT_SECONDS:
        raise ValueError("Validation worker timeout must be between 1 and 3600 seconds")
    return timeout


def validate_listener_host(value: str) -> str:
    """Only permit a loopback listener; the TLS proxy must share this host."""
    try:
        address = ipaddress.ip_address(value)
    except ValueError as exc:
        raise ValueError("Validation worker listener must be a loopback IP address") from exc
    if not address.is_loopback:
        raise ValueError("Validation worker listener must be a loopback IP address")
    return str(address)


async def _await_shielded(task: asyncio.Task):
    """Wait to completion despite repeated cancellation of the caller."""
    cancellation = None
    while True:
        try:
            return await asyncio.shield(task), cancellation, None
        except asyncio.CancelledError as exc:
            if cancellation is None:
                cancellation = exc
            if task.done():
                try:
                    return task.result(), cancellation, None
                except BaseException as error:
                    return None, cancellation, error
        except BaseException as error:
            return None, cancellation, error


class JobManifest(BaseModel):
    """Complete worker input contract; caller cannot select execution policy."""

    model_config = ConfigDict(extra="forbid", frozen=True)
    validation_id: str
    repository_identity: str
    source_revision: str
    resolved_commit_sha: str
    snapshot_digest: str
    exclusion_policy_version: str
    patch_id: str
    patch_version: int = Field(ge=1)
    patch_fingerprint: str
    patch_diff: str = Field(min_length=1, max_length=1_000_000)
    permitted_paths: tuple[str, ...] = Field(min_length=1, max_length=500)
    archive_sha256: str

    @field_validator("validation_id", "patch_id")
    @classmethod
    def valid_uuid(cls, value: str) -> str:
        return str(uuid.UUID(value))

    @field_validator("source_revision", "resolved_commit_sha")
    @classmethod
    def valid_source_revision(cls, value: str) -> str:
        if not _GIT_COMMIT.fullmatch(value):
            raise ValueError("Expected canonical Git commit SHA")
        return value

    @field_validator("snapshot_digest", "patch_fingerprint", "archive_sha256")
    @classmethod
    def valid_content_digest(cls, value: str) -> str:
        if not _SHA256.fullmatch(value):
            raise ValueError("Expected lowercase SHA-256 digest")
        return value


class Check(BaseModel):
    passed: bool
    evidence: dict


class Checks(BaseModel):
    unit: Check
    integration: Check
    contract: Check
    security: Check


class EngineResult(BaseModel):
    checks: Checks
    security_controls_passed: bool
    cleanup_passed: bool


class ValidationEngine(Protocol):
    async def is_ready(self) -> bool: ...
    async def run(self, *, manifest: JobManifest, snapshot: Path, job_file: Path) -> EngineResult: ...


def _digest(root: Path) -> str:
    entries = []
    for current, dirs, files in os.walk(root, followlinks=False):
        dirs.sort()
        for name in list(dirs):
            p = Path(current) / name
            if p.is_symlink():
                dirs.remove(name)
                entries.append((p.relative_to(root).as_posix(), "symlink", 0, os.readlink(p).encode()))
        for name in files:
            p = Path(current) / name
            mode = 0o755 if p.stat(follow_symlinks=False).st_mode & stat.S_IXUSR else 0o644
            if p.is_symlink():
                entries.append((p.relative_to(root).as_posix(), "symlink", 0, os.readlink(p).encode()))
            else:
                entries.append((p.relative_to(root).as_posix(), "file", mode, p))
    digest = hashlib.sha256()
    for name, kind, mode, content in sorted(entries):
        path = name.encode()
        digest.update(kind.encode() + b"\0" + len(path).to_bytes(8, "big") + path + mode.to_bytes(4, "big"))
        if isinstance(content, Path):
            size = content.stat().st_size
            digest.update(size.to_bytes(8, "big"))
            with content.open("rb") as stream:
                while chunk := stream.read(1024 * 1024):
                    digest.update(chunk)
        else:
            digest.update(len(content).to_bytes(8, "big") + content)
    return digest.hexdigest()


def _validate_manifest(manifest: JobManifest) -> None:
    if manifest.repository_identity != _REPO or manifest.source_revision != manifest.resolved_commit_sha:
        raise ValueError("Untrusted repository identity or source revision mismatch")
    if manifest.exclusion_policy_version != "greenfield-demo-v1":
        raise ValueError("Unsupported source exclusion policy")
    if len(set(manifest.permitted_paths)) != len(manifest.permitted_paths):
        raise ValueError("Duplicate permitted path")
    for value in manifest.permitted_paths:
        path = PurePosixPath(value)
        if (path.is_absolute() or not path.parts or any(part in ("", ".", "..") for part in path.parts)
                or "\\" in value or re.match(r"^[A-Za-z]:", value)
                or any(ord(char) < 32 for char in value)):
            raise ValueError("Invalid permitted path")
    diff_paths = []
    for line in manifest.patch_diff.splitlines():
        if line.startswith("diff --git "):
            match = re.fullmatch(r"diff --git a/([^ \t]+) b/([^ \t]+)", line)
            if match is None or match.group(1) != match.group(2):
                raise ValueError("Patch contains an invalid file path")
            diff_paths.append(match.group(1))
    if not diff_paths or any(path not in manifest.permitted_paths for path in diff_paths):
        raise ValueError("Patch exceeds the permitted-path allowlist")
    body = json.dumps({
        "patch_id": manifest.patch_id,
        "patch_version": manifest.patch_version,
        "source_revision": manifest.source_revision,
        "patch_diff": manifest.patch_diff,
    }, sort_keys=True, separators=(",", ":"))
    if hashlib.sha256(body.encode()).hexdigest() != manifest.patch_fingerprint:
        raise ValueError("Patch fingerprint mismatch")


def _extract_snapshot(archive: bytes, destination: Path) -> None:
    seen: set[str] = set()
    total = 0
    with tarfile.open(fileobj=__import__("io").BytesIO(archive), mode="r:") as tar:
        members = tar.getmembers()
        if len(members) > _MAX_FILES:
            raise ValueError("Too many snapshot entries")

        # Validate the complete archive namespace before touching the destination.
        normalized: list[tuple[tarfile.TarInfo, PurePosixPath]] = []
        for member in members:
            if member.issym() or member.islnk():
                raise ValueError("Snapshot archive links are not permitted")
            if not (member.isfile() or member.isdir()):
                raise ValueError("Unsupported snapshot archive entry")

            raw_name = member.name
            if member.isdir() and raw_name.endswith("/"):
                raw_name = raw_name[:-1]
            raw_parts = raw_name.split("/")
            if (
                not raw_name
                or raw_name.startswith("/")
                or "\\" in raw_name
                or re.match(r"^[A-Za-z]:", raw_name)
                or any(part in ("", ".", "..") for part in raw_parts)
                or any(any(ord(char) < 32 for char in part) for part in raw_parts)
            ):
                raise ValueError("Unsafe snapshot archive path")
            rel = PurePosixPath(*raw_parts)
            normalized_name = rel.as_posix()
            if normalized_name in seen:
                raise ValueError("Duplicate normalized snapshot archive path")
            seen.add(normalized_name)
            normalized.append((member, rel))

        root = destination.resolve(strict=True)
        for member, rel in normalized:
            target = destination.joinpath(*rel.parts)
            _ensure_contained_directories(root, rel.parent)
            if member.isdir():
                if target.exists():
                    if target.is_symlink() or not target.is_dir():
                        raise ValueError("Snapshot directory conflicts with an existing entry")
                else:
                    target.mkdir()
                    target.resolve(strict=True).relative_to(root)
            else:
                if member.size > _MAX_FILE:
                    raise ValueError("Snapshot file too large")
                total += member.size
                if total > _MAX_SNAPSHOT_BYTES:
                    raise ValueError("Snapshot too large")
                stream = tar.extractfile(member)
                if stream is None:
                    raise ValueError("Unreadable snapshot archive entry")
                data = stream.read(_MAX_FILE + 1)
                if len(data) != member.size:
                    raise ValueError("Truncated snapshot archive entry")
                with target.open("xb") as output:
                    output.write(data)
                target.chmod(0o755 if member.mode & 0o111 else 0o644)


def _ensure_contained_directories(root: Path, relative: PurePosixPath) -> None:
    """Create missing parents only after checking each step stays under root."""
    current = root
    for part in relative.parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("Snapshot archive path traverses a symlink")
        if current.exists():
            if not current.is_dir():
                raise ValueError("Snapshot parent conflicts with a non-directory entry")
        else:
            current.mkdir()
        try:
            current.resolve(strict=True).relative_to(root)
        except (OSError, ValueError) as exc:
            raise ValueError("Snapshot archive path escapes the extraction root") from exc


def _bounded_evidence(result: EngineResult) -> EngineResult:
    secret_patterns = (
        re.compile(rb"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----\r?\n(?:[A-Za-z0-9+/=]+\r?\n)+-----END [A-Z0-9 ]*PRIVATE KEY-----"),
        re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
        re.compile(rb"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
        re.compile(rb"\bsk-(?:proj-)?[A-Za-z0-9_-]{32,}\b"),
        re.compile(rb"(?i)\b(?:api[_-]?key|access[_-]?token|client[_-]?secret|password|passwd|secret[_-]?key)\b\s*[:=]\s*['\"]?[A-Za-z0-9_./+=:-]{16,}"),
    )
    for check in (result.checks.unit, result.checks.integration, result.checks.contract, result.checks.security):
        raw = json.dumps(check.evidence, default=str).encode("utf-8", "replace")
        for pattern in secret_patterns:
            raw = pattern.sub(b"[REDACTED]", raw)
        raw = raw[:_MAX_OUTPUT]
        # Deliberately return structured, sanitized bounded text only.
        check.evidence = {"output": raw.decode("utf-8", "replace"), "profile": _PROFILE_ID, "profile_version": _PROFILE_VERSION}
    return result


class WorkerService:
    def __init__(self, *, token: str, storage_root: Path, engine: ValidationEngine):
        self.token = token
        self.storage_root = storage_root
        self.engine = engine
        # Bound host-side archive buffering and rootless engine concurrency.
        self.job_semaphore = asyncio.Semaphore(1)

    def authorized(self, authorization: str | None) -> bool:
        supplied = authorization.removeprefix("Bearer ") if authorization else ""
        return bool(self.token) and hmac.compare_digest(supplied.encode(), self.token.encode())

    async def ready(self) -> bool:
        return bool(self.token and await self.engine.is_ready())

    async def execute(self, manifest_bytes: bytes, archive: bytes) -> EngineResult:
        if len(manifest_bytes) > _MAX_MANIFEST or len(archive) > _MAX_ARCHIVE:
            raise ValueError("Validation job exceeds size limits")
        manifest = JobManifest.model_validate_json(manifest_bytes)
        _validate_manifest(manifest)
        if not hmac.compare_digest(hashlib.sha256(archive).hexdigest(), manifest.archive_sha256):
            raise ValueError("Snapshot transfer digest mismatch")
        self.storage_root.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(prefix="validation-", dir=self.storage_root)
        root = Path(temp.name)
        try:
            snapshot = root / "snapshot"
            snapshot.mkdir()
            _extract_snapshot(archive, snapshot)
            if not hmac.compare_digest(_digest(snapshot), manifest.snapshot_digest):
                raise ValueError("Received source snapshot digest mismatch")
            snapshot_root = snapshot.resolve(strict=True)
            for name in manifest.permitted_paths:
                target = (snapshot / Path(*PurePosixPath(name).parts)).resolve(strict=True)
                target.relative_to(snapshot_root)
                if not target.is_file():
                    raise ValueError("Permitted path is not a source file")
            job = root / "job.json"
            job.write_bytes(manifest.model_dump_json().encode())
            result = await self.engine.run(manifest=manifest, snapshot=snapshot, job_file=job)
            if not result.security_controls_passed or not result.cleanup_passed:
                raise RuntimeError("Required sandbox security or cleanup check failed")
            return _bounded_evidence(result)
        finally:
            # TemporaryDirectory cleanup errors propagate and block successful response.
            temp.cleanup()


class FakeValidationEngine:
    """Deterministic test adapter; never executes patch-supplied code or commands."""

    def __init__(self, *, ready: bool = True, checks_pass: bool = True, security: bool = True, cleanup: bool = True):
        self.ready_value = ready
        self.checks_pass = checks_pass
        self.security = security
        self.cleanup = cleanup
        self.calls = 0

    async def is_ready(self) -> bool:
        return self.ready_value

    async def run(self, *, manifest: JobManifest, snapshot: Path, job_file: Path) -> EngineResult:
        self.calls += 1
        check = Check(passed=self.checks_pass, evidence={"message": "fake engine result"})
        return EngineResult(
            checks=Checks(unit=check, integration=check, contract=check, security=check),
            security_controls_passed=self.security,
            cleanup_passed=self.cleanup,
        )


class PodmanEngine:
    """Rootless Podman remote adapter; all engine access remains in this worker."""

    def __init__(self, *, socket_path: Path, image: str, timeout_seconds: int = 900,
                 expected_profile: str = _PROFILE_ID,
                 expected_profile_version: str = _PROFILE_VERSION):
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= _MAX_JOB_TIMEOUT_SECONDS:
            raise ValueError("Validation worker timeout must be between 1 and 3600 seconds")
        if not expected_profile or not expected_profile_version:
            raise ValueError("Expected validation profile identity must be configured")
        self.socket_path = socket_path
        self.image = image
        self.timeout_seconds = timeout_seconds
        self.expected_profile = expected_profile
        self.expected_profile_version = expected_profile_version

    def _valid_config(self) -> bool:
        digest = self.image.rsplit("@sha256:", 1)[-1] if "@sha256:" in self.image else ""
        return bool(_SHA256.fullmatch(digest)) and self.socket_path.exists()

    async def _podman(self, *args: str, timeout: int = 20) -> bytes:
        spawn = asyncio.create_task(asyncio.create_subprocess_exec(
            "podman", "--remote", "--url", f"unix://{self.socket_path}", *args,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        ))
        proc, spawn_cancellation, spawn_error = await _await_shielded(spawn)
        if spawn_cancellation is not None:
            # If spawn failed while cancellation was pending, retain the
            # cancellation. If it created a process, reap it before returning.
            if proc is not None:
                cleanup = asyncio.create_task(self._terminate_and_reap(proc))
                await _await_shielded(cleanup)
            raise spawn_cancellation
        if spawn_error is not None:
            raise spawn_error
        try:
            out, err = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.CancelledError as cancellation:
            cleanup = asyncio.create_task(self._terminate_and_reap(proc))
            await _await_shielded(cleanup)
            raise cancellation
        except asyncio.TimeoutError:
            cleanup = asyncio.create_task(self._terminate_and_reap(proc))
            _, cancellation, cleanup_error = await _await_shielded(cleanup)
            if cancellation is not None:
                raise cancellation
            if cleanup_error is not None:
                raise cleanup_error
            raise RuntimeError("Podman operation timed out")
        if proc.returncode:
            raise RuntimeError("Podman operation failed: " + err[:1024].decode("utf-8", "replace"))
        return out[:64 * 1024]

    @staticmethod
    async def _terminate_and_reap(proc) -> None:
        if proc.returncode is None:
            try:
                proc.terminate()
            except ProcessLookupError:
                pass
        try:
            await asyncio.wait_for(proc.communicate(), timeout=2)
        except asyncio.TimeoutError:
            if proc.returncode is None:
                try:
                    proc.kill()
                except ProcessLookupError:
                    pass
            await proc.communicate()

    async def is_ready(self) -> bool:
        if not self._valid_config():
            return False
        try:
            info = await self._podman("info", "--format", "json")
            data = json.loads(info)
            host = data.get("host", {})
            security = host.get("security", {})
            controllers = set(host.get("cgroupControllers", []))
            if (security.get("rootless") is not True
                    or host.get("cgroupVersion") != "v2"
                    or not {"cpu", "memory", "pids"}.issubset(controllers)):
                return False
            images = await self._podman("image", "exists", self.image)
            return bool(images is not None)
        except Exception:
            return False

    async def run(self, *, manifest: JobManifest, snapshot: Path, job_file: Path) -> EngineResult:
        if not await self.is_ready():
            raise RuntimeError("Rootless Podman is not ready")
        name = "greenfield-validation-" + manifest.validation_id
        original_cancellation = None
        try:
            if not hmac.compare_digest(_digest(snapshot), manifest.snapshot_digest):
                raise RuntimeError("Source snapshot changed before container mount")
            args = [
                "run", "--detach", "--name", name, "--pull=never",
                f"--timeout={self.timeout_seconds}",
                "--network=none", "--user=65532:65532", "--read-only",
                "--read-only-tmpfs=false", "--cap-drop=ALL", "--security-opt=no-new-privileges",
                "--cpus=2", "--memory=2g", "--pids-limit=256",
                "--volume", f"{snapshot}:/run/validation/source:ro,Z",
                "--volume", f"{job_file}:/run/validation/job.json:ro,Z",
                "--tmpfs", "/workspace:rw,size=2147483648,uid=65532,gid=65532,mode=0700",
                self.image, "--profile", self.expected_profile,
                "--version", self.expected_profile_version,
            ]
            await self._podman(*args, timeout=30)
            try:
                wait_output = await asyncio.wait_for(
                    self._podman("wait", "--condition", "exited", name, timeout=self.timeout_seconds + 5),
                    timeout=self.timeout_seconds + 10,
                )
            except asyncio.TimeoutError:
                await self._podman("kill", name, timeout=10)
                raise RuntimeError("Validation profile timed out")
            try:
                exit_text = wait_output.decode("ascii").strip()
                if not re.fullmatch(r"(?:0|[1-9][0-9]*)", exit_text):
                    raise ValueError("Malformed exit code")
                exit_code = int(exit_text)
            except (AttributeError, UnicodeDecodeError, ValueError) as exc:
                raise RuntimeError("Validation container returned an invalid exit status") from exc
            if exit_code != 0:
                raise RuntimeError("Validation container exited unsuccessfully")
            output = await self._podman("logs", name, timeout=20)
            # The fixed image entrypoint emits one JSON result line.
            payload = json.loads(output.decode("utf-8", "replace").splitlines()[-1])
            identity = payload.get("profile")
            if identity != {"name": self.expected_profile, "version": self.expected_profile_version}:
                raise RuntimeError("Validation profile identity mismatch")
            parsed = Checks.model_validate(payload["checks"])
            return EngineResult(checks=parsed, security_controls_passed=True, cleanup_passed=True)
        except asyncio.CancelledError as exc:
            original_cancellation = exc
            raise
        finally:
            # Cleanup failure propagates, so the API can never mark the run PASSED.
            cleanup = asyncio.create_task(
                self._podman("rm", "--ignore", "--force", name, timeout=20)
            )
            _, cleanup_cancellation, cleanup_error = await _await_shielded(cleanup)
            if original_cancellation is not None:
                # A later cancellation during cleanup must not replace the
                # cancellation that initiated process cleanup.
                raise original_cancellation
            if cleanup_error is not None:
                raise cleanup_error
            if cleanup_cancellation is not None:
                raise cleanup_cancellation


def create_app(service: WorkerService) -> FastAPI:
    app = FastAPI(title="Greenfield Validation Worker", docs_url=None, redoc_url=None, openapi_url=None)

    async def authorize(authorization: str | None) -> None:
        if not service.authorized(authorization):
            raise HTTPException(status_code=401, detail="Unauthorized")

    @app.middleware("http")
    async def loopback_transport_boundary(request: Request, call_next):
        peer = request.client.host if request.client else ""
        try:
            local = ipaddress.ip_address(peer).is_loopback
        except ValueError:
            local = False
        if not local:
            from fastapi.responses import JSONResponse
            return JSONResponse(status_code=403, content={"detail": "Worker accepts local proxy traffic only"})
        return await call_next(request)

    @app.get("/internal/v1/ready")
    async def readiness(authorization: str | None = Header(default=None)):
        await authorize(authorization)
        if not await service.ready():
            raise HTTPException(status_code=503, detail="Worker unavailable")
        return {"ready": True}

    @app.post("/internal/v1/jobs")
    async def submit(request: Request, authorization: str | None = Header(default=None)):
        await authorize(authorization)
        if request.headers.get("content-type") != "application/vnd.greenfield.validation-job":
            raise HTTPException(status_code=415, detail="Unsupported job format")
        async with service.job_semaphore:
            prefix = bytearray()
            async for chunk in request.stream():
                prefix.extend(chunk)
                if len(prefix) > _MAX_ARCHIVE + _MAX_MANIFEST + 4:
                    raise HTTPException(status_code=413, detail="Job too large")
            if len(prefix) < 4:
                raise HTTPException(status_code=400, detail="Malformed job")
            manifest_size = int.from_bytes(prefix[:4], "big")
            if manifest_size <= 0 or manifest_size > _MAX_MANIFEST or len(prefix) < 4 + manifest_size:
                raise HTTPException(status_code=400, detail="Malformed job manifest")
            try:
                result = await service.execute(bytes(prefix[4:4 + manifest_size]), bytes(prefix[4 + manifest_size:]))
                return result.model_dump()
            except (ValidationError, ValueError) as exc:
                raise HTTPException(status_code=422, detail="Validation job rejected") from exc
            except Exception as exc:
                raise HTTPException(status_code=503, detail="Validation worker failed closed") from exc

    return app
