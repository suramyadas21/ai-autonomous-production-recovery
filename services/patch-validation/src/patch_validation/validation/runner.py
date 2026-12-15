"""Isolated validation runner contract.

The service deliberately has no host-process fallback. Until a sandbox executor
is configured, a structurally sound proposal ends as an infrastructure transient
and cannot receive a PASSED result.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import io
import json
import tarfile
from typing import Protocol
from urllib.parse import urlsplit

import httpx

from patch_validation.validation.source_snapshot import SourceSnapshot


class ValidationInfrastructureError(Exception):
    """The configured isolation or test infrastructure could not run checks."""


@dataclass(frozen=True)
class CheckResult:
    passed: bool
    evidence: dict


@dataclass(frozen=True)
class ValidationCheckResults:
    unit: CheckResult
    integration: CheckResult
    contract: CheckResult
    security: CheckResult


@dataclass(frozen=True)
class ValidationContext:
    """Verified snapshot and persisted proposal passed to an isolated runner."""

    snapshot: SourceSnapshot
    patch_id: str
    patch_version: int
    patch_fingerprint: str
    source_revision: str
    patch_diff: str
    permitted_paths: tuple[str, ...]
    validation_id: str = ""


class IsolatedValidationRunner(Protocol):
    is_available: bool

    async def run(self, *, context: ValidationContext) -> ValidationCheckResults: ...

    async def is_ready(self) -> bool: ...


class UnconfiguredValidationRunner:
    is_available = False

    async def run(self, *, context: ValidationContext) -> ValidationCheckResults:
        raise ValidationInfrastructureError("Isolated validation environment is unavailable")

    async def is_ready(self) -> bool:
        return False


class WorkerValidationRunner:
    """HTTPS client for the separately deployed isolated validation worker."""

    def __init__(self, base_url: str, token: str, timeout_seconds: int = 900) -> None:
        self.base_url = base_url.rstrip("/")
        self.token = token
        if type(timeout_seconds) is not int or not 1 <= timeout_seconds <= 3600:
            raise ValueError("Validation worker timeout must be between 1 and 3600 seconds")
        self.timeout_seconds = timeout_seconds
        parsed = urlsplit(self.base_url)
        self.is_available = bool(
            self.base_url and self.token and parsed.scheme == "https" and parsed.hostname
            and parsed.username is None and parsed.password is None
            and not parsed.query and not parsed.fragment
        )
        if self.is_available:
            try:
                parsed.port  # Force validation of any configured port.
            except ValueError:
                self.is_available = False

    async def is_ready(self) -> bool:
        if not self.is_available:
            return False
        try:
            async with httpx.AsyncClient(timeout=5.0) as client:
                response = await client.get(
                    f"{self.base_url}/internal/v1/ready",
                    headers={"Authorization": f"Bearer {self.token}"},
                )
            return response.status_code == 200 and response.json().get("ready") is True
        except (httpx.HTTPError, ValueError):
            return False

    async def run(self, *, context: ValidationContext) -> ValidationCheckResults:
        if not await self.is_ready():
            raise ValidationInfrastructureError("Validation worker is unavailable")
        manifest = {
            "validation_id": context.validation_id,
            "repository_identity": context.snapshot.repository_identity,
            "source_revision": context.source_revision,
            "resolved_commit_sha": context.snapshot.commit_sha,
            "snapshot_digest": context.snapshot.digest,
            "exclusion_policy_version": context.snapshot.exclusion_policy_version,
            "patch_id": context.patch_id,
            "patch_version": context.patch_version,
            "patch_fingerprint": context.patch_fingerprint,
            "patch_diff": context.patch_diff,
            "permitted_paths": list(context.permitted_paths),
        }
        archive_stream = io.BytesIO()
        with tarfile.open(fileobj=archive_stream, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for path in sorted(context.snapshot.path.rglob("*")):
                name = path.relative_to(context.snapshot.path).as_posix()
                info = tar.gettarinfo(str(path), arcname=name)
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                info.mtime = 0
                if info.isfile():
                    with path.open("rb") as stream:
                        tar.addfile(info, stream)
                else:
                    tar.addfile(info)
        archive = archive_stream.getvalue()
        manifest["archive_sha256"] = hashlib.sha256(archive).hexdigest()
        encoded = json.dumps(manifest, separators=(",", ":")).encode()
        body = len(encoded).to_bytes(4, "big") + encoded + archive
        try:
            async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
                response = await client.post(
                    f"{self.base_url}/internal/v1/jobs",
                    content=body,
                    headers={
                        "Authorization": f"Bearer {self.token}",
                        "Content-Type": "application/vnd.greenfield.validation-job",
                    },
                )
            response.raise_for_status()
            result = response.json()
            checks = result["checks"]
            return ValidationCheckResults(**{
                name: CheckResult(**checks[name])
                for name in ("unit", "integration", "contract", "security")
            })
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            raise ValidationInfrastructureError("Validation worker request failed") from exc


def get_validation_runner() -> IsolatedValidationRunner:
    """Return the remote worker client; never execute commands on the API host."""
    from shared.config import get_settings

    settings = get_settings()
    return WorkerValidationRunner(
        settings.validation_worker_url,
        settings.validation_worker_token,
        settings.validation_worker_timeout_seconds,
    )
